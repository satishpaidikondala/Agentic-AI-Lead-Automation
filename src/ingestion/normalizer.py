"""Ingestion & payload normalization from Instagram and Website webhooks."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from src.schemas.lead import ContactDetails, LeadSource, NormalizedLead, utc_now_iso
from src.schemas.webhooks import InstagramWebhookPayload, WebsiteFormPayload

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+?\d[\d\s\-()]{7,16}\d)")
HANDLE_RE = re.compile(r"(?:^|\s)@([A-Za-z0-9._]{2,30})")


def normalize_email(email: str | None) -> str | None:
    if not email:
        return None
    cleaned = email.strip().lower()
    return cleaned if "@" in cleaned else None


def normalize_phone(phone: str | None) -> str | None:
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 8:
        return None
    # Keep canonical last 10 digits for Indian/local parity if 10-12 digits with country code
    if len(digits) > 10 and digits.startswith("91") and len(digits) == 12:
        return f"+{digits}"
    if len(digits) == 10:
        return f"+91{digits}"
    return f"+{digits}"


def normalize_handle(handle: str | None) -> str | None:
    if not handle:
        return None
    cleaned = handle.strip().lstrip("@").lower()
    return f"@{cleaned}" if cleaned else None


def extract_contact_from_text(text: str) -> tuple[str | None, str | None, str | None]:
    """Extract fallback email, phone, or @handle embedded inside free text."""
    email_match = EMAIL_RE.search(text)
    phone_match = PHONE_RE.search(text)
    handle_match = HANDLE_RE.search(text)
    return (
        normalize_email(email_match.group(0)) if email_match else None,
        normalize_phone(phone_match.group(0)) if phone_match else None,
        normalize_handle(handle_match.group(1)) if handle_match else None,
    )


def _compute_idempotency_key(channel: str, explicit_id: str | None, payload: dict[str, Any]) -> str:
    if explicit_id and explicit_id.strip():
        return f"{channel}:{explicit_id.strip()}"
    stable = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    digest = hashlib.sha256(f"{channel}:{stable}".encode("utf-8")).hexdigest()[:24]
    return f"{channel}:hash:{digest}"


def normalize_instagram_payload(payload: InstagramWebhookPayload) -> NormalizedLead:
    """Convert an Instagram DM/comment/lead_form webhook into NormalizedLead."""
    text_email, text_phone, text_handle = extract_contact_from_text(payload.message)
    email = normalize_email(payload.email) or text_email
    phone = normalize_phone(payload.phone) or text_phone
    handle = normalize_handle(payload.username) or text_handle

    source_map = {
        "dm": LeadSource.INSTAGRAM_DM,
        "comment": LeadSource.INSTAGRAM_COMMENT,
        "lead_form": LeadSource.INSTAGRAM_LEAD_FORM,
    }
    raw_dict = payload.model_dump()
    idempotency_key = _compute_idempotency_key("instagram", payload.event_id, raw_dict)

    return NormalizedLead(
        idempotency_key=idempotency_key,
        source=source_map[payload.event_type],
        raw_channel="instagram",
        contact=ContactDetails(
            name=payload.full_name.strip() if payload.full_name else None,
            email=email,
            phone=phone,
            instagram_handle=handle,
            external_ids=[f"ig:{payload.sender_id}"],
        ),
        company=payload.company.strip() if payload.company else None,
        location=payload.location.strip() if payload.location else None,
        raw_message=payload.message.strip(),
        structured_hints={
            "event_type": payload.event_type,
            "post_context": payload.post_context,
        },
        received_at=payload.timestamp or utc_now_iso(),
        raw_payload=raw_dict,
    )


def normalize_website_payload(payload: WebsiteFormPayload) -> NormalizedLead:
    """Convert a website consultation form webhook into NormalizedLead."""
    text_email, text_phone, text_handle = extract_contact_from_text(payload.message)
    email = normalize_email(payload.email) or text_email
    phone = normalize_phone(payload.phone) or text_phone
    handle = normalize_handle(payload.instagram_handle) or text_handle

    raw_dict = payload.model_dump()
    idempotency_key = _compute_idempotency_key("website", payload.submission_id, raw_dict)

    hints: dict[str, Any] = {}
    for key in ("role_title", "service_interest", "budget_range", "timeline", "page_url", "utm_source"):
        val = getattr(payload, key)
        if val:
            hints[key] = val.strip()

    return NormalizedLead(
        idempotency_key=idempotency_key,
        source=LeadSource.WEBSITE_FORM,
        raw_channel="website",
        contact=ContactDetails(
            name=payload.name.strip() if payload.name else None,
            email=email,
            phone=phone,
            instagram_handle=handle,
            external_ids=[f"web:{payload.submission_id}"] if payload.submission_id else [],
        ),
        company=payload.company.strip() if payload.company else None,
        location=payload.location.strip() if payload.location else None,
        raw_message=payload.message.strip(),
        structured_hints=hints,
        received_at=payload.timestamp or utc_now_iso(),
        raw_payload=raw_dict,
    )


def normalize_any_payload(channel: str, raw_payload: dict[str, Any]) -> NormalizedLead:
    """Validate and normalize an untyped dict payload from either supported channel."""
    normalized_channel = channel.strip().lower()
    if normalized_channel in ("instagram", "ig", "instagram_dm", "instagram_comment", "instagram_lead_form"):
        return normalize_instagram_payload(InstagramWebhookPayload.model_validate(raw_payload))
    if normalized_channel in ("website", "web", "website_form"):
        return normalize_website_payload(WebsiteFormPayload.model_validate(raw_payload))
    raise ValueError(f"Unsupported lead channel: {channel}")
