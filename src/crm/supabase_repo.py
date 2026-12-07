"""Optional Supabase REST CRM repository matching SQLiteCRMRepository behavior."""

from __future__ import annotations

from typing import Any

import httpx

from src.crm.repository import CRMRepository, CRMStorageError
from src.schemas.audit import AuditLogEntry, ErrorQueueItem
from src.schemas.lead import ContactDetails, LeadRecord


class SupabaseCRMRepository(CRMRepository):
    """Supabase PostgREST-backed CRM repository (used when STORAGE_BACKEND=supabase)."""

    def __init__(self, supabase_url: str, supabase_key: str, *, timeout_seconds: float = 10.0) -> None:
        if not supabase_url or not supabase_key:
            raise ValueError("SUPABASE_URL and SUPABASE_KEY are required for SupabaseCRMRepository.")
        self.base_url = f"{supabase_url.rstrip('/')}/rest/v1"
        self.timeout_seconds = timeout_seconds
        self.headers = {
            "apikey": supabase_key,
            "Authorization": f"Bearer {supabase_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }

    def _request(self, method: str, path: str, **kwargs) -> Any:
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                resp = client.request(method, f"{self.base_url}/{path}", headers=self.headers, **kwargs)
                resp.raise_for_status()
                return resp.json() if resp.text else None
        except Exception as exc:
            raise CRMStorageError(f"Supabase request failed ({method} {path}): {exc}") from exc

    def get_processed_event(self, idempotency_key: str) -> dict[str, Any] | None:
        rows = self._request("GET", "processed_events", params={"idempotency_key": f"eq.{idempotency_key}", "select": "result_summary"})
        return rows[0]["result_summary"] if rows else None

    def save_processed_event(self, idempotency_key: str, lead_id: str, result_summary: dict[str, Any]) -> None:
        self._request(
            "POST",
            "processed_events",
            json={"idempotency_key": idempotency_key, "lead_id": lead_id, "result_summary": result_summary},
        )

    def find_duplicate_lead(self, contact: ContactDetails) -> LeadRecord | None:
        filters = []
        if contact.email:
            filters.append(f"email.eq.{contact.email}")
        if contact.phone:
            filters.append(f"phone.eq.{contact.phone}")
        if contact.instagram_handle:
            filters.append(f"instagram_handle.eq.{contact.instagram_handle}")
        if not filters:
            return None
        rows = self._request("GET", "leads", params={"or": f"({','.join(filters)})", "order": "updated_at.desc", "limit": "1"})
        return LeadRecord.model_validate(rows[0]) if rows else None

    def upsert_lead(self, lead: LeadRecord) -> LeadRecord:
        payload = lead.model_dump()
        payload["email"] = lead.contact.email
        payload["phone"] = lead.contact.phone
        payload["instagram_handle"] = lead.contact.instagram_handle
        payload["external_ids"] = lead.contact.external_ids
        headers = {**self.headers, "Prefer": "resolution=merge-duplicates,return=representation"}
        with httpx.Client(timeout=self.timeout_seconds) as client:
            resp = client.post(f"{self.base_url}/leads", headers=headers, json=payload)
            resp.raise_for_status()
        return lead

    def get_lead(self, lead_id: str) -> LeadRecord | None:
        rows = self._request("GET", "leads", params={"id": f"eq.{lead_id}"})
        return LeadRecord.model_validate(rows[0]) if rows else None

    def list_leads(self) -> list[LeadRecord]:
        rows = self._request("GET", "leads", params={"order": "updated_at.desc"})
        return [LeadRecord.model_validate(r) for r in (rows or [])]

    def save_audit_log(self, entry: AuditLogEntry) -> None:
        self._request("POST", "audit_logs", json=entry.model_dump())

    def list_audit_logs(self, limit: int = 100) -> list[AuditLogEntry]:
        rows = self._request("GET", "audit_logs", params={"order": "created_at.desc", "limit": str(limit)})
        return [AuditLogEntry.model_validate(r) for r in (rows or [])]

    def enqueue_error(self, item: ErrorQueueItem) -> None:
        self._request("POST", "error_queue", json=item.model_dump())

    def list_errors(self, include_resolved: bool = False) -> list[ErrorQueueItem]:
        params = {"order": "created_at.desc"}
        if not include_resolved:
            params["resolved"] = "eq.false"
        rows = self._request("GET", "error_queue", params=params)
        return [ErrorQueueItem.model_validate(r) for r in (rows or [])]
