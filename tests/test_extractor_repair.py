import json

from src.actions.notifier import SimulatedNotifier
from src.config import Settings
from src.crm.repository import SQLiteCRMRepository
from src.llm.base import LLMCallResult, LLMProvider
from src.pipeline.orchestrator import LeadWorkflowOrchestrator
from src.schemas.lead import LeadStatus


class FlakyThenRepairedProvider(LLMProvider):
    model_name = "flaky-test-llm"

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, system_prompt, user_prompt, *, prompt_version, temperature=0.0, timeout_seconds=20.0):
        self.calls += 1
        if self.calls == 1:
            return LLMCallResult(raw_text="NOT VALID JSON {{{", model_name=self.model_name, latency_ms=5.0)
        valid = {
            "qualification": {
                "need": "Custom web platform",
                "budget": "$20k",
                "timeline": "ASAP",
                "decision_maker": "CTO",
                "company": "TestCo",
                "location": "Bangalore",
                "contact_channel": "cto@testco.example",
                "language_detected": "en",
                "missing_fields": [],
                "clarifying_questions": [],
            },
            "proposed_score": "Hot",
            "confidence": 0.91,
            "reason": "Clear urgent CTO request with budget.",
            "signals_used": ["need", "budget", "timeline"],
            "sensitivity_flags": [],
            "is_in_scope": True,
        }
        return LLMCallResult(raw_text=json.dumps(valid), model_name=self.model_name, latency_ms=6.0)


class AlwaysTimeoutProvider(LLMProvider):
    model_name = "timeout-llm"

    def complete(self, system_prompt, user_prompt, *, prompt_version, temperature=0.0, timeout_seconds=20.0):
        raise TimeoutError("Simulated LLM API timeout")


def test_malformed_llm_output_is_repaired(tmp_path):
    repo = SQLiteCRMRepository(tmp_path / "repair.db")
    provider = FlakyThenRepairedProvider()
    orch = LeadWorkflowOrchestrator(
        settings=Settings(llm_provider="mock", llm_max_retries=2),
        repo=repo,
        provider=provider,
        notifier=SimulatedNotifier(),
    )
    res = orch.process_webhook(
        "website",
        {
            "submission_id": "rep_1",
            "name": "Test CTO",
            "email": "cto@testco.example",
            "message": "Need custom web platform ASAP, $20k budget.",
        },
    )
    assert provider.calls == 2
    assert res.lead.status == LeadStatus.FOLLOW_UP_SENT
    assert not res.error_queued


def test_persistent_llm_timeout_queues_error_and_hands_over(tmp_path):
    repo = SQLiteCRMRepository(tmp_path / "timeout.db")
    orch = LeadWorkflowOrchestrator(
        settings=Settings(llm_provider="mock", llm_max_retries=1),
        repo=repo,
        provider=AlwaysTimeoutProvider(),
        notifier=SimulatedNotifier(),
    )
    res = orch.process_webhook(
        "website",
        {
            "submission_id": "to_1",
            "name": "Timeout Lead",
            "email": "to@testco.example",
            "message": "Need AI workflow.",
        },
    )
    assert res.error_queued
    assert res.lead.status == LeadStatus.HANDED_OVER
    assert len(repo.list_errors()) == 1
