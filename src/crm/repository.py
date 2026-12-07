"""CRM repository interface and SQLite implementation with deduplication and idempotency."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from abc import ABC, abstractmethod
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from src.schemas.audit import AuditLogEntry, ErrorQueueItem
from src.schemas.lead import (
    ActivityEvent,
    ContactDetails,
    LeadRecord,
    LeadScore,
    LeadStatus,
    NormalizedLead,
    QualificationData,
    utc_now_iso,
)


class CRMStorageError(RuntimeError):
    """Raised when CRM persistence fails after retries."""


class CRMRepository(ABC):
    """Abstract CRM repository supporting leads, idempotency, audit logs, and error queue."""

    @abstractmethod
    def get_processed_event(self, idempotency_key: str) -> dict[str, Any] | None:
        """Return cached result if this idempotency key was already processed."""

    @abstractmethod
    def save_processed_event(self, idempotency_key: str, lead_id: str, result_summary: dict[str, Any]) -> None:
        """Record an idempotency key to prevent duplicate processing."""

    @abstractmethod
    def find_duplicate_lead(self, contact: ContactDetails) -> LeadRecord | None:
        """Find an existing lead matching normalized email, phone, handle, or external ID."""

    @abstractmethod
    def upsert_lead(self, lead: LeadRecord) -> LeadRecord:
        """Insert or update a LeadRecord."""

    @abstractmethod
    def get_lead(self, lead_id: str) -> LeadRecord | None:
        """Fetch a single lead by ID."""

    @abstractmethod
    def list_leads(self) -> list[LeadRecord]:
        """Return all leads ordered by updated_at descending."""

    @abstractmethod
    def save_audit_log(self, entry: AuditLogEntry) -> None:
        """Persist an audit log entry."""

    @abstractmethod
    def list_audit_logs(self, limit: int = 100) -> list[AuditLogEntry]:
        """List recent audit logs."""

    @abstractmethod
    def enqueue_error(self, item: ErrorQueueItem) -> None:
        """Store a failed step in the error queue for inspection or replay."""

    @abstractmethod
    def list_errors(self, include_resolved: bool = False) -> list[ErrorQueueItem]:
        """List queued failure items."""


def merge_contact_details(existing: ContactDetails, incoming: ContactDetails) -> ContactDetails:
    """Merge non-empty fields from incoming contact into existing contact."""
    merged_ext = list(dict.fromkeys(existing.external_ids + incoming.external_ids))
    return ContactDetails(
        name=existing.name or incoming.name,
        email=existing.email or incoming.email,
        phone=existing.phone or incoming.phone,
        instagram_handle=existing.instagram_handle or incoming.instagram_handle,
        external_ids=merged_ext,
    )


def create_lead_from_normalized(norm: NormalizedLead) -> LeadRecord:
    """Create a fresh LeadRecord in NEW status."""
    now = utc_now_iso()
    return LeadRecord(
        id=f"lead_{uuid.uuid4().hex[:12]}",
        source=norm.source,
        sources_seen=[norm.source.value],
        contact=norm.contact,
        extracted_fields=QualificationData(company=norm.company, location=norm.location),
        status=LeadStatus.NEW,
        owner="ai_agent",
        created_at=now,
        updated_at=now,
        activity_history=[
            ActivityEvent(
                event_type="lead_captured",
                actor=norm.source.value,
                details=f"Captured from {norm.source.value} (key={norm.idempotency_key})",
            )
        ],
    )


class SQLiteCRMRepository(CRMRepository):
    """Zero-config SQLite CRM repository with retry on transient DB locks."""

    def __init__(self, db_path: str | Path = "prewise_leads.db", *, max_retries: int = 2) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.max_retries = max_retries
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _with_retry(self, fn):
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                return fn()
            except sqlite3.OperationalError as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(0.05 * (2**attempt))
        raise CRMStorageError(f"SQLite operation failed after retries: {last_exc}") from last_exc

    def _init_schema(self) -> None:
        def _create() -> None:
            with self._connect() as conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS leads (
                        id TEXT PRIMARY KEY,
                        source TEXT NOT NULL,
                        sources_seen_json TEXT NOT NULL,
                        email TEXT,
                        phone TEXT,
                        instagram_handle TEXT,
                        external_ids_json TEXT NOT NULL,
                        contact_json TEXT NOT NULL,
                        extracted_fields_json TEXT NOT NULL,
                        score_json TEXT,
                        status TEXT NOT NULL,
                        owner TEXT NOT NULL,
                        automated_messages_sent INTEGER NOT NULL DEFAULT 0,
                        opted_out INTEGER NOT NULL DEFAULT 0,
                        handover_reason TEXT,
                        human_feedback_label TEXT,
                        human_feedback_notes TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        last_contacted_at TEXT,
                        activity_history_json TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_leads_email ON leads(email);
                    CREATE INDEX IF NOT EXISTS idx_leads_phone ON leads(phone);
                    CREATE INDEX IF NOT EXISTS idx_leads_handle ON leads(instagram_handle);

                    CREATE TABLE IF NOT EXISTS processed_events (
                        idempotency_key TEXT PRIMARY KEY,
                        lead_id TEXT NOT NULL,
                        result_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS audit_logs (
                        id TEXT PRIMARY KEY,
                        lead_id TEXT,
                        idempotency_key TEXT NOT NULL,
                        masked_input_json TEXT NOT NULL,
                        model_name TEXT NOT NULL,
                        prompt_version TEXT NOT NULL,
                        model_output_json TEXT,
                        decision TEXT NOT NULL,
                        action_taken TEXT NOT NULL,
                        latency_ms REAL NOT NULL,
                        estimated_cost_usd REAL NOT NULL,
                        guardrail_flags_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS error_queue (
                        id TEXT PRIMARY KEY,
                        stage TEXT NOT NULL,
                        idempotency_key TEXT NOT NULL,
                        lead_id TEXT,
                        error_type TEXT NOT NULL,
                        error_message TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        attempts INTEGER NOT NULL DEFAULT 1,
                        resolved INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL
                    );
                    """
                )

        self._with_retry(_create)

    @staticmethod
    def _row_to_lead(row: sqlite3.Row) -> LeadRecord:
        score_raw = json.loads(row["score_json"]) if row["score_json"] else None
        return LeadRecord(
            id=row["id"],
            source=row["source"],
            sources_seen=json.loads(row["sources_seen_json"]),
            contact=ContactDetails.model_validate_json(row["contact_json"]),
            extracted_fields=QualificationData.model_validate_json(row["extracted_fields_json"]),
            score=LeadScore.model_validate(score_raw) if score_raw else None,
            status=LeadStatus(row["status"]),
            owner=row["owner"],
            automated_messages_sent=row["automated_messages_sent"],
            opted_out=bool(row["opted_out"]),
            handover_reason=row["handover_reason"],
            human_feedback_label=row["human_feedback_label"],
            human_feedback_notes=row["human_feedback_notes"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            last_contacted_at=row["last_contacted_at"],
            activity_history=[ActivityEvent.model_validate(x) for x in json.loads(row["activity_history_json"])],
        )

    def get_processed_event(self, idempotency_key: str) -> dict[str, Any] | None:
        def _op():
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT result_json FROM processed_events WHERE idempotency_key = ?",
                    (idempotency_key,),
                ).fetchone()
                return json.loads(row["result_json"]) if row else None

        return self._with_retry(_op)

    def save_processed_event(self, idempotency_key: str, lead_id: str, result_summary: dict[str, Any]) -> None:
        def _op():
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO processed_events (idempotency_key, lead_id, result_json, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (idempotency_key, lead_id, json.dumps(result_summary), utc_now_iso()),
                )

        self._with_retry(_op)

    def find_duplicate_lead(self, contact: ContactDetails) -> LeadRecord | None:
        def _op():
            with self._connect() as conn:
                clauses: list[str] = []
                params: list[str] = []
                if contact.email:
                    clauses.append("email = ?")
                    params.append(contact.email)
                if contact.phone:
                    clauses.append("phone = ?")
                    params.append(contact.phone)
                if contact.instagram_handle:
                    clauses.append("instagram_handle = ?")
                    params.append(contact.instagram_handle)

                if clauses:
                    query = f"SELECT * FROM leads WHERE {' OR '.join(clauses)} ORDER BY updated_at DESC LIMIT 1"
                    row = conn.execute(query, params).fetchone()
                    if row:
                        return self._row_to_lead(row)

                if contact.external_ids:
                    rows = conn.execute("SELECT * FROM leads ORDER BY updated_at DESC").fetchall()
                    incoming_ids = set(contact.external_ids)
                    for row in rows:
                        existing_ids = set(json.loads(row["external_ids_json"]))
                        if incoming_ids & existing_ids:
                            return self._row_to_lead(row)
                return None

        return self._with_retry(_op)

    def upsert_lead(self, lead: LeadRecord) -> LeadRecord:
        def _op():
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO leads (
                        id, source, sources_seen_json, email, phone, instagram_handle,
                        external_ids_json, contact_json, extracted_fields_json, score_json,
                        status, owner, automated_messages_sent, opted_out, handover_reason,
                        human_feedback_label, human_feedback_notes, created_at, updated_at,
                        last_contacted_at, activity_history_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        sources_seen_json = excluded.sources_seen_json,
                        email = excluded.email,
                        phone = excluded.phone,
                        instagram_handle = excluded.instagram_handle,
                        external_ids_json = excluded.external_ids_json,
                        contact_json = excluded.contact_json,
                        extracted_fields_json = excluded.extracted_fields_json,
                        score_json = excluded.score_json,
                        status = excluded.status,
                        owner = excluded.owner,
                        automated_messages_sent = excluded.automated_messages_sent,
                        opted_out = excluded.opted_out,
                        handover_reason = excluded.handover_reason,
                        human_feedback_label = excluded.human_feedback_label,
                        human_feedback_notes = excluded.human_feedback_notes,
                        updated_at = excluded.updated_at,
                        last_contacted_at = excluded.last_contacted_at,
                        activity_history_json = excluded.activity_history_json
                    """,
                    (
                        lead.id,
                        lead.source.value,
                        json.dumps(lead.sources_seen),
                        lead.contact.email,
                        lead.contact.phone,
                        lead.contact.instagram_handle,
                        json.dumps(lead.contact.external_ids),
                        lead.contact.model_dump_json(),
                        lead.extracted_fields.model_dump_json(),
                        lead.score.model_dump_json() if lead.score else None,
                        lead.status.value,
                        lead.owner,
                        lead.automated_messages_sent,
                        int(lead.opted_out),
                        lead.handover_reason,
                        lead.human_feedback_label.value if lead.human_feedback_label else None,
                        lead.human_feedback_notes,
                        lead.created_at,
                        lead.updated_at,
                        lead.last_contacted_at,
                        json.dumps([e.model_dump() for e in lead.activity_history]),
                    ),
                )
            return lead

        return self._with_retry(_op)

    def get_lead(self, lead_id: str) -> LeadRecord | None:
        def _op():
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
                return self._row_to_lead(row) if row else None

        return self._with_retry(_op)

    def list_leads(self) -> list[LeadRecord]:
        def _op():
            with self._connect() as conn:
                rows = conn.execute("SELECT * FROM leads ORDER BY updated_at DESC").fetchall()
                return [self._row_to_lead(r) for r in rows]

        return self._with_retry(_op)

    def save_audit_log(self, entry: AuditLogEntry) -> None:
        def _op():
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO audit_logs (
                        id, lead_id, idempotency_key, masked_input_json, model_name,
                        prompt_version, model_output_json, decision, action_taken,
                        latency_ms, estimated_cost_usd, guardrail_flags_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry.id,
                        entry.lead_id,
                        entry.idempotency_key,
                        json.dumps(entry.masked_input),
                        entry.model_name,
                        entry.prompt_version,
                        json.dumps(entry.model_output) if entry.model_output else None,
                        entry.decision,
                        entry.action_taken,
                        entry.latency_ms,
                        entry.estimated_cost_usd,
                        json.dumps(entry.guardrail_flags),
                        entry.created_at,
                    ),
                )

        self._with_retry(_op)

    def list_audit_logs(self, limit: int = 100) -> list[AuditLogEntry]:
        def _op():
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                return [
                    AuditLogEntry(
                        id=r["id"],
                        lead_id=r["lead_id"],
                        idempotency_key=r["idempotency_key"],
                        masked_input=json.loads(r["masked_input_json"]),
                        model_name=r["model_name"],
                        prompt_version=r["prompt_version"],
                        model_output=json.loads(r["model_output_json"]) if r["model_output_json"] else None,
                        decision=r["decision"],
                        action_taken=r["action_taken"],
                        latency_ms=r["latency_ms"],
                        estimated_cost_usd=r["estimated_cost_usd"],
                        guardrail_flags=json.loads(r["guardrail_flags_json"]),
                        created_at=r["created_at"],
                    )
                    for r in rows
                ]

        return self._with_retry(_op)

    def enqueue_error(self, item: ErrorQueueItem) -> None:
        def _op():
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO error_queue (
                        id, stage, idempotency_key, lead_id, error_type,
                        error_message, payload_json, attempts, resolved, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.id,
                        item.stage,
                        item.idempotency_key,
                        item.lead_id,
                        item.error_type,
                        item.error_message,
                        json.dumps(item.payload),
                        item.attempts,
                        int(item.resolved),
                        item.created_at,
                    ),
                )

        self._with_retry(_op)

    def list_errors(self, include_resolved: bool = False) -> list[ErrorQueueItem]:
        def _op():
            with self._connect() as conn:
                sql = "SELECT * FROM error_queue" if include_resolved else "SELECT * FROM error_queue WHERE resolved = 0"
                rows = conn.execute(f"{sql} ORDER BY created_at DESC").fetchall()
                return [
                    ErrorQueueItem(
                        id=r["id"],
                        stage=r["stage"],
                        idempotency_key=r["idempotency_key"],
                        lead_id=r["lead_id"],
                        error_type=r["error_type"],
                        error_message=r["error_message"],
                        payload=json.loads(r["payload_json"]),
                        attempts=r["attempts"],
                        resolved=bool(r["resolved"]),
                        created_at=r["created_at"],
                    )
                    for r in rows
                ]

        return self._with_retry(_op)
