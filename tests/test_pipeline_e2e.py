from fastapi.testclient import TestClient

from src.api.app import create_app
from src.config import Settings


def test_fastapi_end_to_end_flows(tmp_path):
    cfg = Settings(
        llm_provider="mock",
        sqlite_db_path=str(tmp_path / "api_e2e.db"),
    )
    app = create_app(cfg)
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 200

    # 1. Hot lead -> booking slots sent -> confirm Meet booking
    hot_resp = client.post(
        "/webhooks/website",
        json={
            "submission_id": "api_hot_1",
            "name": "Ananya Rao",
            "email": "ananya@finpulse.example",
            "company": "FinPulse",
            "role_title": "CTO",
            "budget_range": "$25k",
            "timeline": "ASAP",
            "message": "Need AI workflow automation ASAP.",
        },
    )
    assert hot_resp.status_code == 200
    hot_data = hot_resp.json()
    lead_id = hot_data["lead"]["id"]
    assert hot_data["lead"]["score"]["label"] == "Hot"
    assert hot_data["routing"]["action_type"] == "booking_conversation"

    book_resp = client.post(
        f"/api/leads/{lead_id}/book",
        json={"slot": "Tomorrow 11:00 AM IST", "platform": "Google Meet"},
    )
    assert book_resp.status_code == 200
    assert book_resp.json()["status"] == "Booked"

    # 2. Human feedback endpoint
    fb_resp = client.post(
        f"/api/leads/{lead_id}/feedback",
        json={"corrected_label": "Hot", "notes": "Verified qualified CTO"},
    )
    assert fb_resp.status_code == 200
    assert fb_resp.json()["human_feedback_label"] == "Hot"

    # 3. Audit logs & metrics populated and PII masked
    audits = client.get("/api/audit-logs").json()
    assert len(audits) >= 1
    assert audits[0]["masked_input"]["email"] == "a***@finpulse.example"
    assert client.get("/api/metrics").json()["total_leads"] == 1


def test_booking_reply_and_no_reply_conservative_downgrade(tmp_path):
    cfg = Settings(
        llm_provider="mock",
        sqlite_db_path=str(tmp_path / "conv_noreply.db"),
    )
    app = create_app(cfg)
    client = TestClient(app)

    # Hot lead replies selecting MS Teams slot -> transitions to Booked
    hot = client.post(
        "/webhooks/website",
        json={
            "submission_id": "hot_reply_1",
            "name": "Vikram",
            "email": "vikram@med.example",
            "role_title": "Founder",
            "budget_range": "$20k",
            "timeline": "ASAP",
            "message": "Need patient web portal ASAP.",
        },
    ).json()
    hot_id = hot["lead"]["id"]
    reply_resp = client.post(
        f"/api/leads/{hot_id}/reply",
        json={"reply_text": "Tomorrow 04:00 PM IST works great on Microsoft Teams"},
    )
    assert reply_resp.status_code == 200
    assert reply_resp.json()["status"] == "Booked"

    # Warm lead with missing budget receives follow-up; no reply after 48h -> conservative Cold + Nurture
    warm = client.post(
        "/webhooks/instagram",
        json={
            "event_id": "warm_noreply_1",
            "event_type": "dm",
            "sender_id": "ig_warm_1",
            "username": "neha_studio",
            "message": "Want a custom CRM later this year.",
        },
    ).json()
    warm_id = warm["lead"]["id"]
    assert warm["lead"]["score"]["label"] == "Warm"
    no_reply_resp = client.post(f"/api/leads/{warm_id}/no-reply", json={"hours_elapsed": 48})
    assert no_reply_resp.status_code == 200
    body = no_reply_resp.json()
    assert body["status"] == "Nurture"
    assert body["score"]["label"] == "Cold"
    assert body["score"]["override_applied"] == "no_reply_conservative_downgrade"

