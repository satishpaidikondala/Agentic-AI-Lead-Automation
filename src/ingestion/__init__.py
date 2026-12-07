"""Ingestion package."""

from src.ingestion.normalizer import (
    normalize_any_payload,
    normalize_email,
    normalize_handle,
    normalize_instagram_payload,
    normalize_phone,
    normalize_website_payload,
)

__all__ = [
    "normalize_any_payload",
    "normalize_email",
    "normalize_handle",
    "normalize_instagram_payload",
    "normalize_phone",
    "normalize_website_payload",
]
