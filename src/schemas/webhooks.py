"""Inbound webhook schemas for Instagram and Website lead sources."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class InstagramWebhookPayload(BaseModel):
    """Simulated Meta/Instagram DM, comment, or Lead Ad form webhook payload."""

    event_id: str | None = Field(default=None, description="Platform delivery/event ID for idempotency.")
    event_type: Literal["dm", "comment", "lead_form"] = "dm"
    sender_id: str = Field(..., min_length=1, description="Instagram scoped user ID (IGSID).")
    username: str | None = Field(default=None, description="Instagram @handle.")
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    company: str | None = None
    location: str | None = None
    message: str = Field(..., min_length=1, description="Raw text from DM, comment, or form notes.")
    post_context: str | None = Field(default=None, description="Optional ad/post caption context.")
    timestamp: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class WebsiteFormPayload(BaseModel):
    """Inbound website contact / consultation form webhook payload."""

    submission_id: str | None = Field(default=None, description="Form submission UUID for idempotency.")
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    instagram_handle: str | None = None
    company: str | None = None
    role_title: str | None = None
    location: str | None = None
    service_interest: str | None = None
    budget_range: str | None = None
    timeline: str | None = None
    message: str = Field(..., min_length=1, description="Free-text enquiry message from the form.")
    page_url: str | None = None
    utm_source: str | None = None
    timestamp: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
