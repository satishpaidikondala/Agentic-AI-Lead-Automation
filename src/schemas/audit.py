"""Schemas for audit logs, delivery results, and the failure/error queue."""

from typing import Any

from pydantic import BaseModel, Field

from src.schemas.lead import utc_now_iso


class AuditLogEntry(BaseModel):
    """Immutable audit record capturing masked input, LLM output, decision, and telemetry."""

    id: str
    lead_id: str | None = None
    idempotency_key: str
    masked_input: dict[str, Any]
    model_name: str
    prompt_version: str
    model_output: dict[str, Any] | None = None
    decision: str
    action_taken: str
    latency_ms: float = 0.0
    estimated_cost_usd: float = 0.0
    guardrail_flags: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)


class ErrorQueueItem(BaseModel):
    """Dead-letter / retry queue item for LLM, CRM, or delivery failures."""

    id: str
    stage: str
    idempotency_key: str
    lead_id: str | None = None
    error_type: str
    error_message: str
    payload: dict[str, Any] = Field(default_factory=dict)
    attempts: int = 1
    resolved: bool = False
    created_at: str = Field(default_factory=utc_now_iso)


class DeliveryResult(BaseModel):
    """Result of sending an outbound message or creating a meeting invite."""

    success: bool
    channel: str
    attempts: int = 1
    provider_message_id: str | None = None
    error: str | None = None
