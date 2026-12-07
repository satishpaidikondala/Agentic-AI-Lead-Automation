from src.ingestion.normalizer import normalize_any_payload
from src.schemas.lead import LeadSource


def test_normalize_instagram_dm_extracts_inline_email_and_handle():
    norm = normalize_any_payload(
        "instagram",
        {
            "event_id": "evt_123",
            "event_type": "dm",
            "sender_id": "ig_999",
            "username": "Founder_Kiran",
            "message": "Hi, email me at Kiran.Patel@Acme.Example or call +91 98765-43210",
        },
    )
    assert norm.source == LeadSource.INSTAGRAM_DM
    assert norm.idempotency_key == "instagram:evt_123"
    assert norm.contact.email == "kiran.patel@acme.example"
    assert norm.contact.phone == "+919876543210"
    assert norm.contact.instagram_handle == "@founder_kiran"
    assert "ig:ig_999" in norm.contact.external_ids


def test_normalize_website_form_preserves_hints_and_hashes_missing_id():
    norm = normalize_any_payload(
        "website",
        {
            "name": "Priya Nair",
            "email": "PRIYA@LOGITRACK.EXAMPLE",
            "company": "LogiTrack",
            "role_title": "VP Engineering",
            "budget_range": "$18k",
            "message": "Need AWS cloud migration this month.",
        },
    )
    assert norm.source == LeadSource.WEBSITE_FORM
    assert norm.contact.email == "priya@logitrack.example"
    assert norm.idempotency_key.startswith("website:hash:")
    assert norm.structured_hints["role_title"] == "VP Engineering"
    assert norm.structured_hints["budget_range"] == "$18k"
