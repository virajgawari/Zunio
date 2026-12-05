"""Tests for Task 2.1: Deterministic Lead State Machine & Billing Gate."""

from __future__ import annotations

import uuid

import pytest

from app.core.models import Lead, LeadState, PlanStatus, Tenant
from app.core.state_machine import (
    ALLOWED_TRANSITIONS,
    BillingInactiveError,
    InvalidStateTransitionError,
    assert_billing_active,
    can_transition,
    is_ai_paused,
    transition_lead,
)


def _make_lead(state: LeadState) -> Lead:
    return Lead(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        customer_phone="+919876543210",
        preferred_language="en",
        state=state,
        chaser_step=0,
    )


def _make_tenant(plan_status: PlanStatus) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name="Smile Clinic",
        owner_name="Dr. Rao",
        owner_email="rao@example.com",
        owner_whatsapp_phone="+919800000001",
        plan_status=plan_status,
    )


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (start, end)
        for start, targets in ALLOWED_TRANSITIONS.items()
        for end in targets
        if start != LeadState.ESCALATED
    ],
)
def test_all_allowed_transitions_succeed(start: LeadState, end: LeadState) -> None:
    lead = _make_lead(start)
    transition_lead(lead, end, escalation_reason="test" if end == LeadState.ESCALATED else None)
    assert lead.state == end


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (start, end)
        for start in LeadState
        for end in LeadState
        if end != start and end not in ALLOWED_TRANSITIONS[start]
    ],
)
def test_all_forbidden_transitions_raise(start: LeadState, end: LeadState) -> None:
    lead = _make_lead(start)
    with pytest.raises(InvalidStateTransitionError):
        transition_lead(lead, end, owner_resolved=True)
    assert lead.state == start


def test_escalated_pauses_ai_and_requires_owner_resolution_to_exit() -> None:
    lead = _make_lead(LeadState.QUALIFYING)
    transition_lead(lead, LeadState.ESCALATED, escalation_reason="Asked for 50% discount")
    assert is_ai_paused(lead) is True
    assert lead.escalation_reason == "Asked for 50% discount"

    # Cannot exit ESCALATED without owner_resolved=True
    assert can_transition(LeadState.ESCALATED, LeadState.QUALIFYING, owner_resolved=False) is False
    with pytest.raises(InvalidStateTransitionError):
        transition_lead(lead, LeadState.QUALIFYING)

    # Owner resolves -> returns to QUALIFYING and clears escalation_reason
    transition_lead(lead, LeadState.QUALIFYING, owner_resolved=True)
    assert lead.state == LeadState.QUALIFYING
    assert is_ai_paused(lead) is False
    assert lead.escalation_reason is None


def test_reengaging_from_cold_resets_chaser_step() -> None:
    lead = _make_lead(LeadState.COLD)
    lead.chaser_step = 3
    transition_lead(lead, LeadState.QUALIFYING)
    assert lead.state == LeadState.QUALIFYING
    assert lead.chaser_step == 0


@pytest.mark.parametrize("status", [PlanStatus.TRIAL, PlanStatus.ACTIVE])
def test_billing_gate_allows_trial_and_active(status: PlanStatus) -> None:
    assert_billing_active(_make_tenant(status))


@pytest.mark.parametrize("status", [PlanStatus.PAST_DUE, PlanStatus.CANCELLED, PlanStatus.EXPIRED])
def test_billing_gate_blocks_inactive_plans(status: PlanStatus) -> None:
    with pytest.raises(BillingInactiveError):
        assert_billing_active(_make_tenant(status))
