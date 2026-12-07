"""Lead lifecycle state machine enforced strictly in code."""

from __future__ import annotations

from src.schemas.lead import ActivityEvent, LeadRecord, LeadStatus, utc_now_iso


class InvalidStateTransitionError(ValueError):
    """Raised when an invalid LeadStatus transition is attempted."""


VALID_TRANSITIONS: dict[LeadStatus, set[LeadStatus]] = {
    LeadStatus.NEW: {
        LeadStatus.QUALIFYING,
        LeadStatus.HANDED_OVER,
        LeadStatus.OPTED_OUT,
        LeadStatus.CLOSED,
    },
    LeadStatus.QUALIFYING: {
        LeadStatus.SCORED,
        LeadStatus.HANDED_OVER,
        LeadStatus.OPTED_OUT,
        LeadStatus.CLOSED,
    },
    LeadStatus.SCORED: {
        LeadStatus.FOLLOW_UP_SENT,
        LeadStatus.NURTURE,
        LeadStatus.HANDED_OVER,
        LeadStatus.BOOKED,
        LeadStatus.OPTED_OUT,
        LeadStatus.CLOSED,
    },
    LeadStatus.FOLLOW_UP_SENT: {
        LeadStatus.QUALIFYING,
        LeadStatus.BOOKED,
        LeadStatus.HANDED_OVER,
        LeadStatus.NURTURE,
        LeadStatus.CLOSED,
        LeadStatus.OPTED_OUT,
    },
    LeadStatus.NURTURE: {
        LeadStatus.QUALIFYING,
        LeadStatus.FOLLOW_UP_SENT,
        LeadStatus.HANDED_OVER,
        LeadStatus.CLOSED,
        LeadStatus.OPTED_OUT,
    },
    LeadStatus.HANDED_OVER: {
        LeadStatus.QUALIFYING,
        LeadStatus.BOOKED,
        LeadStatus.FOLLOW_UP_SENT,
        LeadStatus.CLOSED,
        LeadStatus.OPTED_OUT,
    },
    LeadStatus.BOOKED: {
        LeadStatus.CLOSED,
        LeadStatus.HANDED_OVER,
        LeadStatus.OPTED_OUT,
    },
    LeadStatus.CLOSED: {
        LeadStatus.QUALIFYING,
        LeadStatus.HANDED_OVER,
        LeadStatus.OPTED_OUT,
    },
    LeadStatus.OPTED_OUT: {
        # Once opted out, only terminal closure is permitted; never re-enter automated sales outreach
        LeadStatus.CLOSED,
    },
}


def can_transition(current: LeadStatus, target: LeadStatus) -> bool:
    """Return True if transitioning from current to target is permitted."""
    if current == target:
        return True
    return target in VALID_TRANSITIONS.get(current, set())


def transition_lead_status(
    lead: LeadRecord,
    target: LeadStatus,
    *,
    actor: str,
    reason: str,
) -> LeadRecord:
    """Validate and apply a status transition, appending an activity history event."""
    if not can_transition(lead.status, target):
        raise InvalidStateTransitionError(
            f"Invalid status transition from '{lead.status.value}' to '{target.value}'"
        )

    previous = lead.status
    lead.status = target
    lead.updated_at = utc_now_iso()
    if target == LeadStatus.OPTED_OUT:
        lead.opted_out = True
    lead.activity_history.append(
        ActivityEvent(
            event_type="status_transition",
            actor=actor,
            details=f"{previous.value} -> {target.value}: {reason}",
            metadata={"from": previous.value, "to": target.value},
        )
    )
    return lead
