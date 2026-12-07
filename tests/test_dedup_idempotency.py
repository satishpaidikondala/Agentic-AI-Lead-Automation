from src.actions.notifier import SimulatedNotifier
from src.config import Settings
from src.crm.repository import SQLiteCRMRepository
from src.llm.providers import OfflineRuleLLMProvider
from src.pipeline.orchestrator import LeadWorkflowOrchestrator


def test_cross_channel_dedup_and_webhook_idempotency(tmp_path):
    repo = SQLiteCRMRepository(tmp_path / "dedup.db")
    notifier = SimulatedNotifier()
    orch = LeadWorkflowOrchestrator(
        settings=Settings(llm_provider="mock"),
        repo=repo,
        provider=OfflineRuleLLMProvider(),
        notifier=notifier,
    )

    web_payload = {
        "submission_id": "sub_100",
        "name": "Ananya Rao",
        "email": "ananya@finpulse.example",
        "company": "FinPulse",
        "role_title": "CTO",
        "budget_range": "$25,000",
        "timeline": "ASAP - 2 weeks",
        "message": "Need an AI KYC workflow built ASAP.",
    }
    res1 = orch.process_webhook("website", web_payload)
    assert not res1.duplicate_event
    assert not res1.merged_existing_lead
    assert len(notifier.sent_messages) == 1

    # Exact repeat webhook must be idempotent (no duplicate lead or message)
    res_repeat = orch.process_webhook("website", web_payload)
    assert res_repeat.duplicate_event
    assert res_repeat.lead.id == res1.lead.id
    assert len(repo.list_leads()) == 1
    assert len(notifier.sent_messages) == 1

    # Same person arriving via Instagram DM must merge into the same lead
    ig_payload = {
        "event_id": "ig_101",
        "event_type": "dm",
        "sender_id": "ig_ananya",
        "username": "ananya_cto",
        "message": "Hey, also reached out on IG! Email is ananya@finpulse.example",
    }
    res2 = orch.process_webhook("instagram", ig_payload)
    assert not res2.duplicate_event
    assert res2.merged_existing_lead
    assert res2.lead.id == res1.lead.id
    assert len(repo.list_leads()) == 1
    assert set(res2.lead.sources_seen) == {"website_form", "instagram_dm"}
    assert res2.lead.contact.instagram_handle == "@ananya_cto"
