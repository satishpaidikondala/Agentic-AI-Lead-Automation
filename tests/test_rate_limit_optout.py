from src.actions.notifier import SimulatedNotifier
from src.config import Settings
from src.crm.repository import SQLiteCRMRepository
from src.llm.providers import OfflineRuleLLMProvider
from src.pipeline.orchestrator import LeadWorkflowOrchestrator
from src.schemas.lead import LeadStatus, RoutingActionType


def test_rate_limit_hands_over_and_opt_out_blocks_messages(tmp_path):
    repo = SQLiteCRMRepository(tmp_path / "limits.db")
    notifier = SimulatedNotifier()
    orch = LeadWorkflowOrchestrator(
        settings=Settings(llm_provider="mock", max_automated_messages_per_lead=2),
        repo=repo,
        provider=OfflineRuleLLMProvider(),
        notifier=notifier,
    )

    for idx in range(1, 4):
        res = orch.process_webhook(
            "website",
            {
                "submission_id": f"rate_{idx}",
                "name": "Repeat Buyer",
                "email": "repeat@company.example",
                "company": "RepeatCo",
                "role_title": "Founder",
                "budget_range": "$15,000",
                "timeline": "This month",
                "message": f"Follow up message #{idx}: need AI automation platform.",
            },
        )

    # First 2 messages sent, 3rd hits rate limit and hands over to human
    assert len(notifier.sent_messages) == 2
    assert res.routing.action_type == RoutingActionType.RATE_LIMIT_HANDOVER
    assert res.lead.status == LeadStatus.HANDED_OVER

    # Opt-out blocks all future automated outreach
    opt_res = orch.process_webhook(
        "website",
        {
            "submission_id": "rate_optout",
            "name": "Repeat Buyer",
            "email": "repeat@company.example",
            "message": "STOP messaging me, please unsubscribe.",
        },
    )
    assert opt_res.lead.status == LeadStatus.OPTED_OUT
    assert opt_res.lead.opted_out is True
    assert len(notifier.sent_messages) == 2

    # Subsequent message to opted-out lead still sends 0 messages
    after_opt = orch.process_webhook(
        "website",
        {
            "submission_id": "rate_after_opt",
            "name": "Repeat Buyer",
            "email": "repeat@company.example",
            "message": "Just testing another enquiry.",
        },
    )
    assert after_opt.routing.action_type == RoutingActionType.OPT_OUT_BLOCKED
    assert len(notifier.sent_messages) == 2


def test_delivery_failure_queues_error_and_hands_over(tmp_path):
    repo = SQLiteCRMRepository(tmp_path / "delivery_err.db")
    failing_notifier = SimulatedNotifier(fail_times=10)
    orch = LeadWorkflowOrchestrator(
        settings=Settings(llm_provider="mock", delivery_max_retries=1),
        repo=repo,
        provider=OfflineRuleLLMProvider(),
        notifier=failing_notifier,
    )
    res = orch.process_webhook(
        "website",
        {
            "submission_id": "del_1",
            "name": "CTO",
            "email": "cto@fail.example",
            "role_title": "CTO",
            "budget_range": "$20,000",
            "timeline": "ASAP",
            "message": "Need custom software build ASAP.",
        },
    )
    assert res.error_queued
    assert res.lead.status == LeadStatus.HANDED_OVER
    assert len(repo.list_errors()) == 1


def test_crm_write_failure_enqueues_error(tmp_path):
    import pytest
    from src.crm.repository import CRMStorageError

    repo = SQLiteCRMRepository(tmp_path / "crm_err.db")

    def failing_upsert(_lead):
        raise CRMStorageError("Simulated Postgres/SQLite write outage")

    repo.upsert_lead = failing_upsert  # type: ignore[method-assign]
    orch = LeadWorkflowOrchestrator(
        settings=Settings(llm_provider="mock"),
        repo=repo,
        provider=OfflineRuleLLMProvider(),
        notifier=SimulatedNotifier(),
    )
    with pytest.raises(CRMStorageError):
        orch.process_webhook(
            "website",
            {
                "submission_id": "crm_fail_1",
                "name": "Buyer",
                "email": "buyer@err.example",
                "message": "Need custom web app.",
            },
        )
    errs = repo.list_errors()
    assert len(errs) == 1
    assert errs[0].stage == "crm_persistence"
