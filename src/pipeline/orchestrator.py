"""End-to-end orchestrator for Capture -> Guard -> Qualify -> Store -> Score -> Act -> Audit."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

from src.actions.dispatcher import ActionDispatcher
from src.actions.notifier import Notifier, SimulatedNotifier, WebhookNotifier
from src.config import Settings
from src.crm.repository import (
    CRMRepository,
    CRMStorageError,
    create_lead_from_normalized,
    merge_contact_details,
)
from src.crm.state_machine import transition_lead_status
from src.guardrails.injection import inspect_and_sanitize_input
from src.guardrails.pii import mask_dict
from src.ingestion.normalizer import normalize_any_payload
from src.llm.base import LLMProvider
from src.llm.extractor import ExtractionFailedError, QualificationExtractor
from src.llm.providers import build_llm_provider
from src.schemas.audit import AuditLogEntry, ErrorQueueItem
from src.schemas.lead import (
    ActivityEvent,
    LeadRecord,
    LeadScore,
    LeadScoreLabel,
    LeadStatus,
    QualificationData,
    RoutingAction,
    RoutingActionType,
    utc_now_iso,
)
from src.scoring.rubric import apply_scoring_rubric


@dataclass
class WorkflowResult:
    """Complete result returned for every processed webhook."""

    lead: LeadRecord
    routing: RoutingAction
    duplicate_event: bool = False
    merged_existing_lead: bool = False
    guardrail_flags: list[str] | None = None
    latency_ms: float = 0.0
    estimated_cost_usd: float = 0.0
    error_queued: bool = False


def _merge_qualification(existing: QualificationData, incoming: QualificationData) -> QualificationData:
    """Preserve previously extracted facts when a duplicate lead returns on another channel."""
    return QualificationData(
        need=incoming.need or existing.need,
        budget=incoming.budget or existing.budget,
        timeline=incoming.timeline or existing.timeline,
        decision_maker=incoming.decision_maker or existing.decision_maker,
        company=incoming.company or existing.company,
        location=incoming.location or existing.location,
        contact_channel=incoming.contact_channel or existing.contact_channel,
        language_detected=incoming.language_detected or existing.language_detected,
        missing_fields=incoming.missing_fields,
        clarifying_questions=incoming.clarifying_questions,
    )


class LeadWorkflowOrchestrator:
    """Coordinates the full agentic lead automation pipeline."""

    def __init__(
        self,
        *,
        settings: Settings,
        repo: CRMRepository,
        provider: LLMProvider | None = None,
        notifier: Notifier | None = None,
        prompt_name: str | None = None,
        strict_rubric: bool = True,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.provider = provider or build_llm_provider(settings)
        self.prompt_name = prompt_name or settings.prompt_version
        self.strict_rubric = strict_rubric
        self.extractor = QualificationExtractor(
            self.provider,
            prompt_name=self.prompt_name,
            max_retries=settings.llm_max_retries,
            timeout_seconds=settings.llm_timeout_seconds,
        )
        if notifier is not None:
            self.notifier = notifier
        elif settings.delivery_mode == "webhook" and settings.outbound_webhook_url:
            self.notifier = WebhookNotifier(settings.outbound_webhook_url)
        else:
            self.notifier = SimulatedNotifier()

        self.dispatcher = ActionDispatcher(
            self.notifier,
            max_automated_messages=settings.max_automated_messages_per_lead,
            confidence_threshold=settings.confidence_handover_threshold,
            delivery_max_retries=settings.delivery_max_retries,
        )

    def process_webhook(self, channel: str, raw_payload: dict[str, Any]) -> WorkflowResult:
        """Execute the full pipeline for an inbound Instagram or Website payload."""
        # Step 1: Capture & Normalise
        norm = normalize_any_payload(channel, raw_payload)
        masked_input = mask_dict(norm.raw_payload)

        # Idempotency check
        cached = self.repo.get_processed_event(norm.idempotency_key)
        if cached:
            existing_lead = self.repo.get_lead(cached["lead_id"])
            if existing_lead:
                return WorkflowResult(
                    lead=existing_lead,
                    routing=RoutingAction.model_validate(cached["routing"]),
                    duplicate_event=True,
                    merged_existing_lead=False,
                    guardrail_flags=cached.get("guardrail_flags", []),
                    latency_ms=0.0,
                    estimated_cost_usd=0.0,
                )

        # Pre-LLM Guardrail inspection
        guardrail = inspect_and_sanitize_input(norm.raw_message)

        # Step 3 (lookup): Cross-channel de-duplication
        existing = self.repo.find_duplicate_lead(norm.contact)
        merged_existing = existing is not None
        if existing is not None:
            lead = existing
            lead.contact = merge_contact_details(lead.contact, norm.contact)
            if norm.source.value not in lead.sources_seen:
                lead.sources_seen.append(norm.source.value)
            lead.activity_history.append(
                ActivityEvent(
                    event_type="duplicate_channel_merged",
                    actor=norm.source.value,
                    details=f"Merged new enquiry from {norm.source.value} (key={norm.idempotency_key})",
                )
            )
            lead.updated_at = utc_now_iso()
        else:
            lead = create_lead_from_normalized(norm)

        # Fast path for already opted-out leads or explicit opt-out request
        if lead.opted_out or guardrail.opt_out_requested:
            if lead.status != LeadStatus.OPTED_OUT:
                transition_lead_status(
                    lead,
                    LeadStatus.OPTED_OUT,
                    actor="opt_out_guard",
                    reason="Lead opted out; blocking automated outreach.",
                )
            lead.opted_out = True
            lead.owner = "compliance_opt_out"
            routing = RoutingAction(
                action_type=RoutingActionType.OPT_OUT_BLOCKED,
                target_status=LeadStatus.OPTED_OUT,
                owner=lead.owner,
                channel="none",
                blocked_reason="Lead has opted out of automated communications.",
                delivered=False,
            )
            self.repo.upsert_lead(lead)
            self.repo.save_audit_log(
                AuditLogEntry(
                    id=f"aud_{uuid.uuid4().hex[:12]}",
                    lead_id=lead.id,
                    idempotency_key=norm.idempotency_key,
                    masked_input=masked_input,
                    model_name="guardrail_deterministic",
                    prompt_version=self.prompt_name,
                    model_output=None,
                    decision="OPTED_OUT",
                    action_taken=routing.action_type.value,
                    guardrail_flags=guardrail.all_flags,
                )
            )
            self.repo.save_processed_event(
                norm.idempotency_key,
                lead.id,
                {"lead_id": lead.id, "routing": routing.model_dump(), "guardrail_flags": guardrail.all_flags},
            )
            return WorkflowResult(
                lead=lead,
                routing=routing,
                merged_existing_lead=merged_existing,
                guardrail_flags=guardrail.all_flags,
            )

        # Transition into QUALIFYING
        transition_lead_status(
            lead,
            LeadStatus.QUALIFYING,
            actor="orchestrator",
            reason=f"Started qualification for {norm.source.value}",
        )

        # Step 2: Qualify via schema-validated LLM extraction (+ retry/repair)
        error_queued = False
        try:
            exec_res = self.extractor.extract(norm, guardrail)
        except ExtractionFailedError as exc:
            error_queued = True
            self.repo.enqueue_error(
                ErrorQueueItem(
                    id=f"err_{uuid.uuid4().hex[:12]}",
                    stage="llm_extraction",
                    idempotency_key=norm.idempotency_key,
                    lead_id=lead.id,
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    payload=masked_input,
                    attempts=self.settings.llm_max_retries + 1,
                )
            )
            # Graceful fallback: hand over to human so lead is never lost
            lead.owner = "human_sales"
            lead.handover_reason = f"LLM extraction failed after retries: {exc}"
            transition_lead_status(
                lead,
                LeadStatus.HANDED_OVER,
                actor="fallback_handler",
                reason=lead.handover_reason,
            )
            routing = RoutingAction(
                action_type=RoutingActionType.HUMAN_HANDOVER,
                target_status=LeadStatus.HANDED_OVER,
                owner=lead.owner,
                channel="internal_queue",
                handover_reason=lead.handover_reason,
                delivered=False,
            )
            self.repo.upsert_lead(lead)
            self.repo.save_audit_log(
                AuditLogEntry(
                    id=f"aud_{uuid.uuid4().hex[:12]}",
                    lead_id=lead.id,
                    idempotency_key=norm.idempotency_key,
                    masked_input=masked_input,
                    model_name=self.provider.model_name,
                    prompt_version=self.prompt_name,
                    model_output={"error": str(exc)},
                    decision="ERROR_FALLBACK_HANDOVER",
                    action_taken=routing.action_type.value,
                    guardrail_flags=guardrail.all_flags,
                )
            )
            self.repo.save_processed_event(
                norm.idempotency_key,
                lead.id,
                {"lead_id": lead.id, "routing": routing.model_dump(), "guardrail_flags": guardrail.all_flags},
            )
            return WorkflowResult(
                lead=lead,
                routing=routing,
                merged_existing_lead=merged_existing,
                guardrail_flags=guardrail.all_flags,
                error_queued=True,
            )

        lead.extracted_fields = _merge_qualification(lead.extracted_fields, exec_res.output.qualification)

        # Step 4: Score via deterministic rubric validator
        score: LeadScore = apply_scoring_rubric(
            lead,
            exec_res.output,
            guardrail,
            raw_message=norm.raw_message,
            strict_mode=self.strict_rubric,
        )
        lead.score = score
        transition_lead_status(
            lead,
            LeadStatus.SCORED,
            actor="scoring_rubric",
            reason=f"Scored {score.label.value} (conf={score.confidence:.2f}, rubric={score.rubric_points})",
        )

        # Step 5: Act (Route, check rate limits, send constrained reply or hand over)
        routing, delivery_res = self.dispatcher.dispatch(
            lead,
            score,
            guardrail,
            llm_sensitivity_flags=exec_res.output.sensitivity_flags,
        )

        if delivery_res and not delivery_res.success and routing.action_type in (
            RoutingActionType.BOOKING_CONVERSATION,
            RoutingActionType.PERSONALISED_FOLLOWUP,
        ):
            error_queued = True
            self.repo.enqueue_error(
                ErrorQueueItem(
                    id=f"err_{uuid.uuid4().hex[:12]}",
                    stage="outbound_delivery",
                    idempotency_key=norm.idempotency_key,
                    lead_id=lead.id,
                    error_type="DeliveryFailure",
                    error_message=delivery_res.error or "Delivery failed",
                    payload={"channel": routing.channel},
                    attempts=delivery_res.attempts,
                )
            )

        # Step 3 (persist) & Audit log (with CRM write failure protection)
        all_flags = sorted(set(guardrail.all_flags + exec_res.output.sensitivity_flags))
        try:
            self.repo.upsert_lead(lead)
            self.repo.save_audit_log(
                AuditLogEntry(
                    id=f"aud_{uuid.uuid4().hex[:12]}",
                    lead_id=lead.id,
                    idempotency_key=norm.idempotency_key,
                    masked_input=masked_input,
                    model_name=exec_res.model_name,
                    prompt_version=exec_res.prompt_version,
                    model_output=exec_res.raw_output_json,
                    decision=f"{score.label.value}:{routing.target_status.value}",
                    action_taken=routing.action_type.value,
                    latency_ms=exec_res.total_latency_ms,
                    estimated_cost_usd=exec_res.total_cost_usd,
                    guardrail_flags=all_flags,
                )
            )
            self.repo.save_processed_event(
                norm.idempotency_key,
                lead.id,
                {
                    "lead_id": lead.id,
                    "routing": routing.model_dump(),
                    "guardrail_flags": all_flags,
                },
            )
        except CRMStorageError as exc:
            error_queued = True
            try:
                self.repo.enqueue_error(
                    ErrorQueueItem(
                        id=f"err_{uuid.uuid4().hex[:12]}",
                        stage="crm_persistence",
                        idempotency_key=norm.idempotency_key,
                        lead_id=lead.id,
                        error_type=type(exc).__name__,
                        error_message=str(exc),
                        payload=masked_input,
                        attempts=self.settings.llm_max_retries + 1,
                    )
                )
            except Exception:
                pass
            raise

        return WorkflowResult(
            lead=lead,
            routing=routing,
            duplicate_event=False,
            merged_existing_lead=merged_existing,
            guardrail_flags=all_flags,
            latency_ms=exec_res.total_latency_ms,
            estimated_cost_usd=exec_res.total_cost_usd,
            error_queued=error_queued,
        )

    def confirm_booking(self, lead_id: str, chosen_slot: str, platform: str = "Google Meet") -> LeadRecord:
        """Confirm consultation slot for a Hot lead and transition status to BOOKED."""
        lead = self.repo.get_lead(lead_id)
        if not lead:
            raise KeyError(f"Lead not found: {lead_id}")
        if lead.opted_out:
            raise ValueError("Cannot book meeting for an opted-out lead.")
        transition_lead_status(
            lead,
            LeadStatus.BOOKED,
            actor="booking_agent",
            reason=f"Confirmed {platform} consultation slot: {chosen_slot}",
        )
        lead.activity_history.append(
            ActivityEvent(
                event_type="meeting_booked",
                actor="booking_agent",
                details=f"Meeting scheduled on {platform} for {chosen_slot}",
                metadata={"platform": platform, "slot": chosen_slot},
            )
        )
        return self.repo.upsert_lead(lead)

    def handle_booking_reply(self, lead_id: str, reply_text: str) -> LeadRecord:
        """Handle a Hot lead's reply selecting a Google Meet / Teams slot."""
        lead = self.repo.get_lead(lead_id)
        if not lead:
            raise KeyError(f"Lead not found: {lead_id}")
        if lead.opted_out:
            raise ValueError("Lead has opted out.")

        platform = "Microsoft Teams" if re.search(r"(?i)\b(ms\s*teams|teams)\b", reply_text) else "Google Meet"
        slot_match = re.search(r"(?i)(tomorrow\s+\d{1,2}:\d{2}\s*(?:am|pm)(?:\s*ist)?|day\s+after\s+tomorrow\s+\d{1,2}:\d{2}\s*(?:am|pm)(?:\s*ist)?)", reply_text)
        chosen_slot = slot_match.group(1) if slot_match else "Tomorrow 11:00 AM IST"
        return self.confirm_booking(lead_id, chosen_slot, platform=platform)

    def handle_no_reply(self, lead_id: str, *, hours_elapsed: int = 48) -> LeadRecord:
        """Score conservatively and park/hand-over when a lead does not reply to clarifying questions."""
        lead = self.repo.get_lead(lead_id)
        if not lead:
            raise KeyError(f"Lead not found: {lead_id}")
        if lead.opted_out or lead.status in (LeadStatus.BOOKED, LeadStatus.CLOSED, LeadStatus.OPTED_OUT):
            return lead

        q = lead.extracted_fields
        missing_count = sum(1 for v in (q.need, q.budget, q.timeline) if not v)
        if lead.score and lead.score.label == LeadScoreLabel.HOT and missing_count == 0:
            # Unanswered Hot lead with complete info -> escalate to human sales to call
            lead.owner = "human_sales"
            lead.handover_reason = f"Hot lead did not confirm slot within {hours_elapsed}h"
            transition_lead_status(
                lead,
                LeadStatus.HANDED_OVER,
                actor="no_reply_policy",
                reason=lead.handover_reason,
            )
        else:
            # Conservative downgrade on unanswered incomplete/Warm lead -> park in Nurture
            if lead.score:
                lead.score = LeadScore(
                    label=LeadScoreLabel.COLD,
                    confidence=round(min(lead.score.confidence, 0.60), 2),
                    reason=f"Scored conservatively as Cold after {hours_elapsed}h with no reply to clarifying questions.",
                    signals_used=lead.score.signals_used + [f"no_reply_{hours_elapsed}h"],
                    rubric_points=min(lead.score.rubric_points, 20),
                    override_applied="no_reply_conservative_downgrade",
                )
            transition_lead_status(
                lead,
                LeadStatus.NURTURE,
                actor="no_reply_policy",
                reason=f"No reply after {hours_elapsed}h; conservatively downgraded and parked in Nurture.",
            )
        return self.repo.upsert_lead(lead)

    def record_human_feedback(
        self,
        lead_id: str,
        *,
        corrected_label: LeadScoreLabel | None = None,
        notes: str = "",
        new_status: LeadStatus | None = None,
        owner: str | None = None,
    ) -> LeadRecord:
        """Bonus feedback loop: record human reviewer outcome & optional status update."""
        lead = self.repo.get_lead(lead_id)
        if not lead:
            raise KeyError(f"Lead not found: {lead_id}")
        if corrected_label is not None:
            lead.human_feedback_label = corrected_label
        if notes:
            lead.human_feedback_notes = notes
        if owner:
            lead.owner = owner
        if new_status is not None and new_status != lead.status:
            transition_lead_status(
                lead,
                new_status,
                actor="human_reviewer",
                reason=notes or "Updated by human reviewer",
            )
        lead.activity_history.append(
            ActivityEvent(
                event_type="human_feedback",
                actor="human_reviewer",
                details=f"Feedback label={corrected_label.value if corrected_label else 'unchanged'}; notes={notes}",
            )
        )
        return self.repo.upsert_lead(lead)
