"""FastAPI application exposing webhook endpoints, CRM API, human review actions, and web dashboard."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from src.config import BASE_DIR, Settings, get_settings
from src.crm import build_crm_repository
from src.pipeline.orchestrator import LeadWorkflowOrchestrator
from src.schemas.lead import LeadScoreLabel, LeadStatus


TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


class SimulateWebhookRequest(BaseModel):
    channel: str
    payload: dict[str, Any]


class BookMeetingRequest(BaseModel):
    slot: str
    platform: str = "Google Meet"


class LeadReplyRequest(BaseModel):
    reply_text: str


class NoReplyRequest(BaseModel):
    hours_elapsed: int = 48


class HumanFeedbackRequest(BaseModel):
    corrected_label: LeadScoreLabel | None = None
    notes: str = ""
    new_status: LeadStatus | None = None
    owner: str | None = None


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    repo = build_crm_repository(cfg)
    orchestrator = LeadWorkflowOrchestrator(settings=cfg, repo=repo)
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    app = FastAPI(
        title="Prewise Agentic Lead Automation",
        version="0.1.0",
        description="Capture, Qualify, Score, Route, and Hand Over leads from Instagram and Website.",
    )
    app.state.settings = cfg
    app.state.repo = repo
    app.state.orchestrator = orchestrator

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "provider": cfg.resolve_provider(),
            "prompt_version": cfg.prompt_version,
            "storage_backend": cfg.storage_backend,
        }

    @app.get("/", response_class=HTMLResponse)
    def dashboard(request: Request):
        sample_path = BASE_DIR / "data" / "sample_webhooks.json"
        samples = json.loads(sample_path.read_text(encoding="utf-8")) if sample_path.exists() else {}
        return templates.TemplateResponse(
            request=request,
            name="dashboard.html",
            context={
                "samples_json": json.dumps(samples),
                "provider": cfg.resolve_provider(),
                "prompt_version": cfg.prompt_version,
            },
        )

    @app.post("/webhooks/instagram")
    def ingest_instagram(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            res = orchestrator.process_webhook("instagram", payload)
            return _serialize_workflow_result(res)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/webhooks/website")
    def ingest_website(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            res = orchestrator.process_webhook("website", payload)
            return _serialize_workflow_result(res)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/simulate")
    def simulate_webhook(req: SimulateWebhookRequest) -> dict[str, Any]:
        try:
            res = orchestrator.process_webhook(req.channel, req.payload)
            return _serialize_workflow_result(res)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/leads")
    def list_leads() -> list[dict[str, Any]]:
        return [lead.model_dump() for lead in repo.list_leads()]

    @app.get("/api/leads/{lead_id}")
    def get_lead(lead_id: str) -> dict[str, Any]:
        lead = repo.get_lead(lead_id)
        if not lead:
            raise HTTPException(status_code=404, detail="Lead not found")
        return lead.model_dump()

    @app.post("/api/leads/{lead_id}/book")
    def book_lead(lead_id: str, req: BookMeetingRequest) -> dict[str, Any]:
        try:
            lead = orchestrator.confirm_booking(lead_id, req.slot, req.platform)
            return lead.model_dump()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/leads/{lead_id}/reply")
    def booking_reply(lead_id: str, req: LeadReplyRequest) -> dict[str, Any]:
        try:
            lead = orchestrator.handle_booking_reply(lead_id, req.reply_text)
            return lead.model_dump()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/leads/{lead_id}/no-reply")
    def no_reply_timeout(lead_id: str, req: NoReplyRequest) -> dict[str, Any]:
        try:
            lead = orchestrator.handle_no_reply(lead_id, hours_elapsed=req.hours_elapsed)
            return lead.model_dump()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/leads/{lead_id}/feedback")
    def submit_feedback(lead_id: str, req: HumanFeedbackRequest) -> dict[str, Any]:
        try:
            lead = orchestrator.record_human_feedback(
                lead_id,
                corrected_label=req.corrected_label,
                notes=req.notes,
                new_status=req.new_status,
                owner=req.owner,
            )
            return lead.model_dump()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/audit-logs")
    def list_audit_logs(limit: int = 50) -> list[dict[str, Any]]:
        return [entry.model_dump() for entry in repo.list_audit_logs(limit=limit)]

    @app.get("/api/errors")
    def list_errors(include_resolved: bool = False) -> list[dict[str, Any]]:
        return [item.model_dump() for item in repo.list_errors(include_resolved=include_resolved)]

    @app.get("/api/metrics")
    def live_metrics() -> dict[str, Any]:
        leads = repo.list_leads()
        counts = {"Hot": 0, "Warm": 0, "Cold": 0, "Unscored": 0}
        status_counts: dict[str, int] = {}
        for l in leads:
            if l.score:
                counts[l.score.label.value] = counts.get(l.score.label.value, 0) + 1
            else:
                counts["Unscored"] += 1
            status_counts[l.status.value] = status_counts.get(l.status.value, 0) + 1
        return {
            "total_leads": len(leads),
            "scores": counts,
            "statuses": status_counts,
            "error_queue_open": len(repo.list_errors(include_resolved=False)),
            "audit_log_count": len(repo.list_audit_logs(limit=500)),
        }

    return app


def _serialize_workflow_result(res) -> dict[str, Any]:
    return {
        "lead": res.lead.model_dump(),
        "routing": res.routing.model_dump(),
        "duplicate_event": res.duplicate_event,
        "merged_existing_lead": res.merged_existing_lead,
        "guardrail_flags": res.guardrail_flags or [],
        "latency_ms": res.latency_ms,
        "estimated_cost_usd": res.estimated_cost_usd,
        "error_queued": res.error_queued,
    }


app = create_app()
