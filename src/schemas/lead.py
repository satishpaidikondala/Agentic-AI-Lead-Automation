"""Canonical schemas for normalised leads, LLM extraction, scoring, routing, and CRM storage."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat()


class LeadSource(str, Enum):
    """Supported inbound lead channels."""

    INSTAGRAM_DM = "instagram_dm"
    INSTAGRAM_COMMENT = "instagram_comment"
    INSTAGRAM_LEAD_FORM = "instagram_lead_form"
    WEBSITE_FORM = "website_form"


class LeadStatus(str, Enum):
    """Defined lead lifecycle states."""

    NEW = "New"
    QUALIFYING = "Qualifying"
    SCORED = "Scored"
    FOLLOW_UP_SENT = "Follow-up Sent"
    NURTURE = "Nurture"
    HANDED_OVER = "Handed Over"
    BOOKED = "Booked"
    CLOSED = "Closed"
    OPTED_OUT = "Opted-out"


class LeadScoreLabel(str, Enum):
    """Lead priority classifications."""

    HOT = "Hot"
    WARM = "Warm"
    COLD = "Cold"


class RoutingActionType(str, Enum):
    """Automated or human handover actions."""

    BOOKING_CONVERSATION = "booking_conversation"
    PERSONALISED_FOLLOWUP = "personalised_followup"
    NURTURE_PARK = "nurture_park"
    HUMAN_HANDOVER = "human_handover"
    OPT_OUT_BLOCKED = "opt_out_blocked"
    RATE_LIMIT_HANDOVER = "rate_limit_handover"


class ContactDetails(BaseModel):
    """Normalized contact identity fields."""

    name: str | None = None
    email: str | None = None
    phone: str | None = None
    instagram_handle: str | None = None
    external_ids: list[str] = Field(default_factory=list)


class NormalizedLead(BaseModel):
    """Canonical representation produced by Step 1 (Capture & Normalise)."""

    idempotency_key: str
    source: LeadSource
    raw_channel: Literal["instagram", "website"]
    contact: ContactDetails
    company: str | None = None
    location: str | None = None
    raw_message: str
    structured_hints: dict[str, Any] = Field(default_factory=dict)
    received_at: str = Field(default_factory=utc_now_iso)
    raw_payload: dict[str, Any] = Field(default_factory=dict)


class QualificationData(BaseModel):
    """Structured qualification output extracted from the lead."""

    need: str | None = Field(default=None, description="Requested service/project scope.")
    budget: str | None = Field(default=None, description="Stated budget or budget tier.")
    timeline: str | None = Field(default=None, description="Urgency or target launch timeline.")
    decision_maker: str | None = Field(
        default=None,
        description="Whether sender is founder/CTO/VP/buyer or researcher/student/unknown.",
    )
    company: str | None = None
    location: str | None = None
    contact_channel: str | None = Field(
        default=None,
        description="Best verified contact handle/email/phone extracted or confirmed.",
    )
    language_detected: str = Field(default="en", description="Detected language/style e.g. en, hinglish, regional.")
    missing_fields: list[str] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(
        default_factory=list,
        max_length=2,
        description="Up to 2 concise clarifying questions when critical info is missing.",
    )


class LLMExtractionOutput(BaseModel):
    """Schema-validated combined LLM output for qualification + initial score proposal."""

    qualification: QualificationData
    proposed_score: LeadScoreLabel
    confidence: float = Field(..., ge=0.0, le=1.0)
    reason: str = Field(..., min_length=3, max_length=400)
    signals_used: list[str] = Field(default_factory=list)
    sensitivity_flags: list[str] = Field(
        default_factory=list,
        description="LLM-observed flags e.g. complaint, legal_threat, abuse, human_requested, opt_out.",
    )
    is_in_scope: bool = Field(
        default=True,
        description="True if relevant to technology/AI/software services; False for spam/unrelated.",
    )


class LeadScore(BaseModel):
    """Final calibrated score after deterministic rubric & guardrail validation."""

    label: LeadScoreLabel
    confidence: float = Field(..., ge=0.0, le=1.0)
    reason: str
    signals_used: list[str] = Field(default_factory=list)
    rubric_points: int = Field(default=0, ge=0, le=100)
    override_applied: str | None = None


class ActivityEvent(BaseModel):
    """Timestamped CRM activity timeline entry."""

    timestamp: str = Field(default_factory=utc_now_iso)
    event_type: str
    actor: str
    details: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class RoutingAction(BaseModel):
    """Decision and rendered outbound/handover payload from Step 5 (Act)."""

    action_type: RoutingActionType
    target_status: LeadStatus
    owner: str
    channel: str
    message_text: str | None = None
    proposed_slots: list[str] = Field(default_factory=list)
    handover_reason: str | None = None
    delivered: bool = False
    blocked_reason: str | None = None


class LeadRecord(BaseModel):
    """Full CRM lead entity stored in SQLite / Supabase."""

    id: str
    source: LeadSource
    sources_seen: list[str] = Field(default_factory=list)
    contact: ContactDetails
    extracted_fields: QualificationData = Field(default_factory=QualificationData)
    score: LeadScore | None = None
    status: LeadStatus = LeadStatus.NEW
    owner: str = "ai_agent"
    automated_messages_sent: int = 0
    opted_out: bool = False
    handover_reason: str | None = None
    human_feedback_label: LeadScoreLabel | None = None
    human_feedback_notes: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)
    last_contacted_at: str | None = None
    activity_history: list[ActivityEvent] = Field(default_factory=list)
