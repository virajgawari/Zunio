"""Deterministic Lead State Machine & Billing Gate (docs/SPEC.md Section 3)."""

from __future__ import annotations

from app.core.models import Lead, LeadState, PlanStatus, Tenant

ALLOWED_TRANSITIONS: dict[LeadState, frozenset[LeadState]] = {
    LeadState.NEW: frozenset({LeadState.QUALIFYING, LeadState.BOOKED, LeadState.ESCALATED}),
    LeadState.QUALIFYING: frozenset(
        {LeadState.SLOT_PROPOSED, LeadState.BOOKED, LeadState.COLD, LeadState.ESCALATED}
    ),
    LeadState.SLOT_PROPOSED: frozenset(
        {LeadState.BOOKED, LeadState.QUALIFYING, LeadState.COLD, LeadState.ESCALATED}
    ),
    LeadState.BOOKED: frozenset({LeadState.QUALIFYING, LeadState.ESCALATED}),
    LeadState.COLD: frozenset({LeadState.QUALIFYING, LeadState.ESCALATED}),
    LeadState.ESCALATED: frozenset({LeadState.QUALIFYING, LeadState.BOOKED}),
}

ACTIVE_BILLING_STATUSES: frozenset[PlanStatus] = frozenset(
    {PlanStatus.TRIAL, PlanStatus.ACTIVE}
)


class InvalidStateTransitionError(ValueError):
    """Raised when an illegal lead state transition is attempted."""


class BillingInactiveError(PermissionError):
    """Raised when a tenant's plan_status blocks AI pipeline execution."""


def is_billing_active(plan_status: PlanStatus) -> bool:
    return plan_status in ACTIVE_BILLING_STATUSES


def assert_billing_active(tenant: Tenant) -> None:
    if not is_billing_active(tenant.plan_status):
        raise BillingInactiveError(
            f"Tenant {tenant.id} plan_status is '{tenant.plan_status.value}'; AI pipeline blocked."
        )


def is_ai_paused(lead: Lead) -> bool:
    """AI replies and Agent 4 chasers are paused while a lead is ESCALATED."""
    return lead.state == LeadState.ESCALATED


def can_transition(
    current: LeadState,
    target: LeadState,
    *,
    owner_resolved: bool = False,
) -> bool:
    if current == target:
        return True
    if current == LeadState.ESCALATED and not owner_resolved:
        return False
    return target in ALLOWED_TRANSITIONS[current]


def transition_lead(
    lead: Lead,
    target: LeadState,
    *,
    escalation_reason: str | None = None,
    owner_resolved: bool = False,
) -> Lead:
    """Validate and apply a lead state transition in-place."""
    current = lead.state
    if current == target:
        if target == LeadState.ESCALATED and escalation_reason:
            lead.escalation_reason = escalation_reason
        return lead

    if not can_transition(current, target, owner_resolved=owner_resolved):
        extra = " (owner_resolved=True required to exit ESCALATED)" if current == LeadState.ESCALATED else ""
        raise InvalidStateTransitionError(
            f"Illegal lead state transition: {current.value} -> {target.value}{extra}"
        )

    lead.state = target

    if target == LeadState.ESCALATED:
        lead.escalation_reason = escalation_reason or lead.escalation_reason or "Escalated to owner."
    elif current == LeadState.ESCALATED and owner_resolved:
        lead.escalation_reason = None
        lead.offtopic_count = 0

    if target in (LeadState.BOOKED, LeadState.QUALIFYING) and current == LeadState.COLD:
        lead.chaser_step = 0
    elif target == LeadState.BOOKED:
        lead.chaser_step = 0

    return lead
