"""Lead routing, rate-limit/opt-out enforcement, template rendering, and handover dispatch."""

from __future__ import annotations

from src.actions.notifier import Notifier, deliver_with_retries
from src.crm.state_machine import transition_lead_status
from src.guardrails.injection import GuardrailAssessment
from src.guardrails.output_guard import load_approved_config, render_approved_template
from src.schemas.audit import DeliveryResult
from src.schemas.lead import (
    ActivityEvent,
    LeadRecord,
    LeadScore,
    LeadScoreLabel,
    LeadStatus,
    RoutingAction,
    RoutingActionType,
    utc_now_iso,
)


class ActionDispatcher:
    """Decides and executes Step 5 (Act) based on score, confidence, guardrails, and limits."""

    def __init__(
        self,
        notifier: Notifier,
        *,
        max_automated_messages: int = 3,
        confidence_threshold: float = 0.65,
        delivery_max_retries: int = 2,
    ) -> None:
        self.notifier = notifier
        self.max_automated_messages = max_automated_messages
        self.confidence_threshold = confidence_threshold
        self.delivery_max_retries = delivery_max_retries

    @staticmethod
    def _preferred_channel(lead: LeadRecord) -> tuple[str, str | None]:
        if lead.contact.email:
            return "email", lead.contact.email
        if lead.contact.instagram_handle:
            return "instagram_dm", lead.contact.instagram_handle
        if lead.contact.phone:
            return "whatsapp_or_sms", lead.contact.phone
        return "internal_queue", None

    def dispatch(
        self,
        lead: LeadRecord,
        score: LeadScore,
        guardrail: GuardrailAssessment,
        *,
        llm_sensitivity_flags: list[str] | None = None,
    ) -> tuple[RoutingAction, DeliveryResult | None]:
        """Compute routing decision, enforce guardrails/limits, and execute outbound delivery."""
        cfg = load_approved_config()
        channel, recipient = self._preferred_channel(lead)
        display_name = lead.contact.name or "there"
        need_summary = lead.extracted_fields.need or "your technology project"
        combined_sensitivity = sorted(
            set(guardrail.sensitive_flags + (llm_sensitivity_flags or []))
        )

        # 1. Opt-out guard (highest priority: never send automated marketing/sales messages)
        if lead.opted_out or guardrail.opt_out_requested or "opt_out" in combined_sensitivity:
            if lead.status != LeadStatus.OPTED_OUT:
                transition_lead_status(
                    lead,
                    LeadStatus.OPTED_OUT,
                    actor="guardrail_opt_out",
                    reason="Lead requested opt-out or is already opted out.",
                )
            lead.opted_out = True
            lead.owner = "compliance_opt_out"
            action = RoutingAction(
                action_type=RoutingActionType.OPT_OUT_BLOCKED,
                target_status=LeadStatus.OPTED_OUT,
                owner=lead.owner,
                channel=channel,
                blocked_reason="Lead has opted out of automated communications.",
                delivered=False,
            )
            return action, None

        # 2. Sensitive escalation (complaints, legal threats, abuse, explicit human request)
        escalate_flags = sorted(
            set(combined_sensitivity) & {"legal_threat", "complaint", "abuse", "human_requested"}
        )
        if escalate_flags:
            owner = "human_support" if set(escalate_flags) & {"legal_threat", "complaint", "abuse"} else "human_sales"
            reason = f"Sensitive case flagged ({', '.join(escalate_flags)})"
            lead.owner = owner
            lead.handover_reason = reason
            transition_lead_status(lead, LeadStatus.HANDED_OVER, actor="guardrail_router", reason=reason)

            # Send calm handover acknowledgement only for non-abusive / non-legal-threat cases if reachable
            delivery_res: DeliveryResult | None = None
            ack_msg: str | None = None
            if recipient and not (set(escalate_flags) & {"abuse", "legal_threat"}):
                ack_msg = render_approved_template("human_handover_ack", {"name": display_name})
                delivery_res = deliver_with_retries(
                    self.notifier,
                    channel=channel,
                    recipient=recipient,
                    message=ack_msg,
                    max_retries=self.delivery_max_retries,
                )
            action = RoutingAction(
                action_type=RoutingActionType.HUMAN_HANDOVER,
                target_status=LeadStatus.HANDED_OVER,
                owner=owner,
                channel=channel,
                message_text=ack_msg,
                handover_reason=reason,
                delivered=bool(delivery_res and delivery_res.success),
            )
            return action, delivery_res

        # 3. Low-confidence or prompt-injection handover
        if score.confidence < self.confidence_threshold or guardrail.injection_detected:
            reasons = []
            if score.confidence < self.confidence_threshold:
                reasons.append(f"low confidence ({score.confidence:.2f} < {self.confidence_threshold:.2f})")
            if guardrail.injection_detected:
                reasons.append("prompt injection attempt detected")
            reason = "Human review required: " + "; ".join(reasons)
            lead.owner = "human_sales"
            lead.handover_reason = reason
            transition_lead_status(lead, LeadStatus.HANDED_OVER, actor="confidence_router", reason=reason)
            action = RoutingAction(
                action_type=RoutingActionType.HUMAN_HANDOVER,
                target_status=LeadStatus.HANDED_OVER,
                owner=lead.owner,
                channel=channel,
                handover_reason=reason,
                delivered=False,
            )
            return action, None

        # 4. Automated message rate limit check
        if lead.automated_messages_sent >= self.max_automated_messages:
            reason = f"Automated message limit reached ({lead.automated_messages_sent}/{self.max_automated_messages})"
            lead.owner = "human_sales"
            lead.handover_reason = reason
            transition_lead_status(lead, LeadStatus.HANDED_OVER, actor="rate_limiter", reason=reason)
            action = RoutingAction(
                action_type=RoutingActionType.RATE_LIMIT_HANDOVER,
                target_status=LeadStatus.HANDED_OVER,
                owner=lead.owner,
                channel=channel,
                handover_reason=reason,
                blocked_reason=reason,
                delivered=False,
            )
            return action, None

        # 5. Score-based automated routing
        slots = cfg.get("approved_consultation_slots", [])
        if score.label == LeadScoreLabel.HOT:
            if not recipient:
                # Hot lead without reachable contact details -> immediate human review rather than dropping
                reason = "Hot lead missing direct contact channel (email/phone/handle)"
                lead.owner = "human_sales"
                lead.handover_reason = reason
                transition_lead_status(lead, LeadStatus.HANDED_OVER, actor="score_router", reason=reason)
                return (
                    RoutingAction(
                        action_type=RoutingActionType.HUMAN_HANDOVER,
                        target_status=LeadStatus.HANDED_OVER,
                        owner=lead.owner,
                        channel=channel,
                        handover_reason=reason,
                        delivered=False,
                    ),
                    None,
                )

            clarifying = (
                lead.extracted_fields.clarifying_questions[0]
                if lead.extracted_fields.clarifying_questions
                else ""
            )
            msg = render_approved_template(
                "hot_booking",
                {
                    "name": display_name,
                    "need": need_summary,
                    "platform": "Google Meet or Microsoft Teams",
                    "slot_1": slots[0] if len(slots) > 0 else "Tomorrow 11:00 AM IST",
                    "slot_2": slots[1] if len(slots) > 1 else "Tomorrow 04:00 PM IST",
                    "slot_3": slots[2] if len(slots) > 2 else "Day After Tomorrow 11:30 AM IST",
                    "clarifying_question": clarifying,
                },
            )
            delivery_res = deliver_with_retries(
                self.notifier,
                channel=channel,
                recipient=recipient,
                message=msg,
                max_retries=self.delivery_max_retries,
            )
            if delivery_res.success:
                lead.automated_messages_sent += 1
                lead.last_contacted_at = utc_now_iso()
                transition_lead_status(
                    lead,
                    LeadStatus.FOLLOW_UP_SENT,
                    actor="booking_agent",
                    reason="Sent Hot-lead consultation booking options (Google Meet / Teams).",
                )
            else:
                lead.owner = "human_sales"
                lead.handover_reason = f"Booking message delivery failed: {delivery_res.error}"
                transition_lead_status(
                    lead,
                    LeadStatus.HANDED_OVER,
                    actor="delivery_fallback",
                    reason=lead.handover_reason,
                )

            return (
                RoutingAction(
                    action_type=RoutingActionType.BOOKING_CONVERSATION,
                    target_status=lead.status,
                    owner=lead.owner,
                    channel=channel,
                    message_text=msg,
                    proposed_slots=slots,
                    delivered=delivery_res.success,
                    handover_reason=lead.handover_reason,
                ),
                delivery_res,
            )

        if score.label == LeadScoreLabel.WARM:
            questions = lead.extracted_fields.clarifying_questions or [
                "your target timeline and approximate budget range"
            ]
            questions_inline = " and ".join(q.rstrip("?") for q in questions[:2])
            msg = render_approved_template(
                "warm_followup",
                {
                    "name": display_name,
                    "need": need_summary,
                    "questions_inline": questions_inline,
                },
            )
            if recipient:
                delivery_res = deliver_with_retries(
                    self.notifier,
                    channel=channel,
                    recipient=recipient,
                    message=msg,
                    max_retries=self.delivery_max_retries,
                )
            else:
                delivery_res = DeliveryResult(success=False, channel=channel, error="No contact channel available")

            if delivery_res.success:
                lead.automated_messages_sent += 1
                lead.last_contacted_at = utc_now_iso()
                transition_lead_status(
                    lead,
                    LeadStatus.FOLLOW_UP_SENT,
                    actor="followup_agent",
                    reason="Sent Warm-lead personalised follow-up with clarifying questions.",
                )
            else:
                lead.owner = "human_sales"
                lead.handover_reason = f"Warm follow-up delivery skipped/failed: {delivery_res.error}"
                transition_lead_status(
                    lead,
                    LeadStatus.HANDED_OVER,
                    actor="delivery_fallback",
                    reason=lead.handover_reason,
                )

            return (
                RoutingAction(
                    action_type=RoutingActionType.PERSONALISED_FOLLOWUP,
                    target_status=lead.status,
                    owner=lead.owner,
                    channel=channel,
                    message_text=msg,
                    delivered=delivery_res.success,
                    handover_reason=lead.handover_reason,
                ),
                delivery_res,
            )

        # Cold lead -> low-touch nurture or park
        msg = render_approved_template("cold_nurture", {"name": display_name})
        delivery_res = None
        if recipient:
            delivery_res = deliver_with_retries(
                self.notifier,
                channel=channel,
                recipient=recipient,
                message=msg,
                max_retries=self.delivery_max_retries,
            )
            if delivery_res.success:
                lead.automated_messages_sent += 1
                lead.last_contacted_at = utc_now_iso()
        transition_lead_status(
            lead,
            LeadStatus.NURTURE,
            actor="nurture_router",
            reason="Cold lead parked in low-touch nurture.",
        )
        lead.activity_history.append(
            ActivityEvent(
                event_type="nurture_parked",
                actor="nurture_router",
                details="Lead parked in low-touch nurture list.",
            )
        )
        return (
            RoutingAction(
                action_type=RoutingActionType.NURTURE_PARK,
                target_status=LeadStatus.NURTURE,
                owner=lead.owner,
                channel=channel,
                message_text=msg if recipient else None,
                delivered=bool(delivery_res and delivery_res.success),
            ),
            delivery_res,
        )
