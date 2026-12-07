"""PII masking helpers for safe audit trails and application logs."""

from __future__ import annotations

import re
from typing import Any

EMAIL_RE = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})")
PHONE_RE = re.compile(r"(\+?\d[\d\s\-()]{4,12})(\d{4})")


def mask_email(email: str) -> str:
    """Mask email local-part while preserving domain for debugging."""
    return EMAIL_RE.sub(r"\1***\2", email)


def mask_phone(phone: str) -> str:
    """Mask all but the last 4 digits of a phone number."""
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 6:
        return "***"
    return f"{'*' * (len(digits) - 4)}{digits[-4:]}"


def mask_text(text: str) -> str:
    """Mask inline emails and phone numbers in free text."""
    masked = mask_email(text)
    masked = PHONE_RE.sub(lambda m: mask_phone(m.group(0)), masked)
    return masked


def mask_dict(data: Any) -> Any:
    """Recursively mask PII fields inside dictionaries and lists."""
    if isinstance(data, dict):
        out: dict[str, Any] = {}
        for k, v in data.items():
            key_lower = str(k).lower()
            if isinstance(v, str):
                if "email" in key_lower:
                    out[k] = mask_email(v)
                elif "phone" in key_lower or "mobile" in key_lower:
                    out[k] = mask_phone(v)
                elif key_lower in ("name", "full_name") and len(v.strip()) > 1:
                    parts = v.strip().split()
                    out[k] = " ".join(f"{p[0]}***" for p in parts)
                else:
                    out[k] = mask_text(v)
            else:
                out[k] = mask_dict(v)
        return out
    if isinstance(data, list):
        return [mask_dict(item) for item in data]
    if isinstance(data, str):
        return mask_text(data)
    return data
