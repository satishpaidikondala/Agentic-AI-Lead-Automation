import pytest

from src.crm.state_machine import InvalidStateTransitionError, transition_lead_status
from src.schemas.lead import ContactDetails, LeadRecord, LeadSource, LeadStatus


def _sample_lead(status: LeadStatus = LeadStatus.NEW) -> LeadRecord:
    return LeadRecord(
        id="lead_test1",
        source=LeadSource.WEBSITE_FORM,
        sources_seen=["website_form"],
        contact=ContactDetails(email="a@test.example"),
        status=status,
    )


def test_valid_happy_path_transitions():
    lead = _sample_lead(LeadStatus.NEW)
    transition_lead_status(lead, LeadStatus.QUALIFYING, actor="test", reason="start")
    transition_lead_status(lead, LeadStatus.SCORED, actor="test", reason="scored")
    transition_lead_status(lead, LeadStatus.FOLLOW_UP_SENT, actor="test", reason="sent")
    transition_lead_status(lead, LeadStatus.BOOKED, actor="test", reason="confirmed")
    assert lead.status == LeadStatus.BOOKED
    assert len(lead.activity_history) == 4


def test_invalid_transitions_raise_in_code():
    lead = _sample_lead(LeadStatus.NEW)
    with pytest.raises(InvalidStateTransitionError):
        transition_lead_status(lead, LeadStatus.BOOKED, actor="test", reason="skip")

    opted = _sample_lead(LeadStatus.OPTED_OUT)
    with pytest.raises(InvalidStateTransitionError):
        transition_lead_status(opted, LeadStatus.FOLLOW_UP_SENT, actor="test", reason="spam")
