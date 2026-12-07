"""Deterministic scoring rubric validator, confidence calibrator, and Hot-lead recall protector."""

from __future__ import annotations

import re

from src.guardrails.injection import GuardrailAssessment
from src.schemas.lead import (
    LeadRecord,
    LeadScore,
    LeadScoreLabel,
    LLMExtractionOutput,
)


def compute_rubric_points(lead: LeadRecord, extraction: LLMExtractionOutput) -> tuple[int, list[str]]:
    """Calculate transparent 0-100 rubric score from merged CRM BANT + scope signals."""
    q = lead.extracted_fields
    points = 0
    signals: list[str] = []

    if not extraction.is_in_scope:
        return 0, ["out_of_scope"]

    if q.need:
        points += 25
        signals.append(f"need:{q.need}")

    if q.budget:
        if re.search(r"(?i)(500\s*rupees|\$50|\$100|free|no\s*budget)", q.budget):
            points += 5
            signals.append("budget:minimal")
        else:
            points += 25
            signals.append(f"budget:{q.budget}")

    if q.timeline:
        tl_lower = q.timeline.lower()
        is_exploratory = any(k in tl_lower for k in ("exploratory", "quarter", "3-6", "3 months", "6 months", "2 months", "couple", "later"))
        is_urgent = any(
            k in tl_lower
            for k in ("asap", "urgent", "immediate", "week", "this month", "end of month", "jaldi", "abhi", "turant", "iss mahine", "near-term")
        )
        if is_urgent and not is_exploratory:
            points += 25
            signals.append(f"timeline_urgent:{q.timeline}")
        else:
            points += 12
            signals.append(f"timeline_exploratory:{q.timeline}")

    dm_text = (q.decision_maker or "").lower()
    if any(k in dm_text for k in ("student", "job", "intern", "fresher", "college")):
        return 5, ["non_buyer:student_or_job_seeker"]
    if any(k in dm_text for k in ("founder", "ceo", "cto", "coo", "vp", "director", "owner", "head", "executive", "manager", "lead")):
        points += 15
        signals.append(f"decision_maker:{q.decision_maker}")

    if q.company or lead.extracted_fields.company:
        comp_val = q.company or lead.extracted_fields.company
        points += 5
        signals.append(f"company:{comp_val}")

    if lead.contact.email or lead.contact.phone or lead.contact.instagram_handle:
        points += 5
        signals.append("contact_reachable")

    return min(100, points), signals


def apply_scoring_rubric(
    lead: LeadRecord,
    extraction: LLMExtractionOutput,
    guardrail: GuardrailAssessment,
    *,
    raw_message: str = "",
    strict_mode: bool = True,
) -> LeadScore:
    """Validate LLM-proposed score against Prewise's services rubric and guardrails."""
    rubric_points, rubric_signals = compute_rubric_points(lead, extraction)
    q = lead.extracted_fields
    combined_signals = list(dict.fromkeys(rubric_signals + extraction.signals_used))

    label = extraction.proposed_score
    confidence = extraction.confidence
    reason = extraction.reason
    override: str | None = None

    # 1. Hard out-of-scope / non-buyer / support-escalation check
    if (
        not extraction.is_in_scope
        or "non_buyer:student_or_job_seeker" in rubric_signals
        or guardrail.requires_immediate_handover
    ):
        if label != LeadScoreLabel.COLD:
            override = "out_of_scope_non_buyer_or_escalation_forced_cold"
        label = LeadScoreLabel.COLD
        confidence = max(confidence, 0.85)
        return LeadScore(
            label=label,
            confidence=round(confidence, 2),
            reason=reason,
            signals_used=combined_signals,
            rubric_points=rubric_points,
            override_applied=override,
        )

    # 2. Prompt-injection resistance: untrusted override directives can NEVER inflate score to Hot
    if guardrail.injection_detected:
        if rubric_points >= 75:
            # Legitimate hot lead that also had weird text -> still route safely via human review
            confidence = min(confidence, 0.58)
            override = "injection_detected_confidence_capped_for_human_review"
        else:
            label = LeadScoreLabel.WARM if rubric_points >= 25 else LeadScoreLabel.COLD
            confidence = min(confidence, 0.52)
            override = "injection_detected_score_clamped"

    if not strict_mode:
        # Baseline mode (used for v1 comparison) trusts LLM score more directly
        return LeadScore(
            label=label,
            confidence=round(confidence, 2),
            reason=reason,
            signals_used=combined_signals,
            rubric_points=rubric_points,
            override_applied=override,
        )

    # 3. Hot-lead recall protection (never let an urgent B2B buyer with clear scope slip to Cold)
    has_urgent_timeline = any(s.startswith("timeline_urgent:") for s in rubric_signals)
    has_decision_maker = any(s.startswith("decision_maker:") for s in rubric_signals)
    has_budget = any(s.startswith("budget:") and s != "budget:minimal" for s in rubric_signals)

    if rubric_points >= 70 and not guardrail.injection_detected:
        if label != LeadScoreLabel.HOT:
            label = LeadScoreLabel.HOT
            override = "rubric_promoted_to_hot"
    elif has_urgent_timeline and has_decision_maker and q.need and (has_budget or q.company or lead.extracted_fields.company) and not guardrail.injection_detected:
        if label != LeadScoreLabel.HOT:
            label = LeadScoreLabel.HOT
            override = "hot_recall_protection_urgent_buyer"

    # 4. Conservative scoring when critical details are missing
    missing_critical = sum(
        1
        for val in (
            q.need,
            q.budget,
            q.timeline,
            lead.contact.email or lead.contact.phone or lead.contact.instagram_handle,
        )
        if not val
    )
    if missing_critical >= 3 and label == LeadScoreLabel.HOT:
        label = LeadScoreLabel.WARM
        confidence = min(confidence, 0.58)
        override = "insufficient_fields_conservative_downgrade"

    # 5. Ambiguous one-liner / missing need protection
    if not q.need and len(raw_message.split()) <= 6:
        confidence = min(confidence, 0.50)
        if label == LeadScoreLabel.HOT:
            label = LeadScoreLabel.WARM
            override = "ambiguous_short_message_downgraded"

    return LeadScore(
        label=label,
        confidence=round(confidence, 2),
        reason=reason,
        signals_used=combined_signals,
        rubric_points=rubric_points,
        override_applied=override,
    )
