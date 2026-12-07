"""CRM package."""

from src.config import Settings
from src.crm.repository import (
    CRMRepository,
    CRMStorageError,
    SQLiteCRMRepository,
    create_lead_from_normalized,
    merge_contact_details,
)
from src.crm.state_machine import InvalidStateTransitionError, VALID_TRANSITIONS, can_transition, transition_lead_status
from src.crm.supabase_repo import SupabaseCRMRepository


def build_crm_repository(settings: Settings) -> CRMRepository:
    """Instantiate SQLite or Supabase repository based on config."""
    if settings.storage_backend == "supabase":
        return SupabaseCRMRepository(settings.supabase_url, settings.supabase_key)
    return SQLiteCRMRepository(settings.sqlite_db_path)


__all__ = [
    "CRMRepository",
    "CRMStorageError",
    "InvalidStateTransitionError",
    "SQLiteCRMRepository",
    "SupabaseCRMRepository",
    "VALID_TRANSITIONS",
    "build_crm_repository",
    "can_transition",
    "create_lead_from_normalized",
    "merge_contact_details",
    "transition_lead_status",
]
