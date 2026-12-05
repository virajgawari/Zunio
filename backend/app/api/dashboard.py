"""Vendor Settings & Read-Only Lead Log API endpoints (Task 4.1)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, time
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.onboarding import TenantResponse, serialize_tenant
from app.core.auth import AuthClaims, require_tenant_owner
from app.core.db import get_db
from app.core.models import (
    Appointment,
    AppointmentStatus,
    AutomationMode,
    KnowledgeChunk,
    Lead,
    LeadState,
    Message,
    MessageDirection,
    Tenant,
)
from app.core.state_machine import transition_lead
from app.services.gcal import DEFAULT_WORKING_HOURS, WEEKDAY_KEYS

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

_GUARDRAIL_KEYWORDS = (
    "discount",
    "price",
    "pricing",
    "unverified",
    "hallucinat",
    "rate card",
    "offer",
    "negotiate",
    "off",
)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class ModeUpdateRequest(BaseModel):
    automation_mode: AutomationMode


class ModeUpdateResponse(BaseModel):
    tenant_id: uuid.UUID
    automation_mode: AutomationMode


class DashboardStats(BaseModel):
    total_leads: int
    booked_leads: int
    escalated_leads: int
    qualifying_leads: int
    cold_leads: int
    total_messages: int
    knowledge_chunks_count: int
    confirmed_appointments: int
    confirmed_bookings_value: float = 0.0
    after_hours_bookings_count: int = 0
    after_hours_bookings_value: float = 0.0
    bookings_currency: str = "INR"
    price_guardrails_triggered: int = 0
    verified_replies_count: int = 0
    reminders_sent: int = 0


class DashboardOverviewResponse(BaseModel):
    tenant: TenantResponse
    stats: DashboardStats


class LeadLogItem(BaseModel):
    id: uuid.UUID
    customer_phone: str
    customer_name: str | None = None
    preferred_language: str
    state: LeadState
    interested_service: str | None = None
    chaser_step: int
    escalation_reason: str | None = None
    message_count: int
    last_customer_msg_at: datetime | None = None
    last_outbound_msg_at: datetime | None = None
    created_at: datetime | None = None


class CitationItem(BaseModel):
    chunk_id: uuid.UUID
    source_label: str
    source_type: str = "manual"
    excerpt: str


class LeadMessageItem(BaseModel):
    id: uuid.UUID
    direction: MessageDirection
    content: str
    agent_name: str | None = None
    critic_verdict: str | None = None
    cited_sources: list[CitationItem] = Field(default_factory=list)
    created_at: datetime | None = None


class DraftApproveRequest(BaseModel):
    edited_content: str | None = Field(default=None, min_length=1, max_length=2000)


class OwnerReplyRequest(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    hand_back_to_ai: bool = False


class OwnerReplyResponse(BaseModel):
    message: LeadMessageItem
    lead_state: LeadState
    escalation_reason: str | None = None


async def _get_tenant_or_404(db: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = result.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    return tenant


def _parse_hhmm(value: str) -> time | None:
    try:
        parts = value.strip().split(":")
        return time(hour=int(parts[0]), minute=int(parts[1]))
    except (ValueError, IndexError):
        return None


def _is_after_hours(
    dt: datetime | None,
    working_hours: dict[str, Any] | None,
    tz_name: str | None,
) -> bool:
    if dt is None:
        return False
    try:
        tz = ZoneInfo(tz_name or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        tz = UTC
    aware_dt = dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    local_dt = aware_dt.astimezone(tz)
    hours_map = working_hours if working_hours else DEFAULT_WORKING_HOURS
    day_window = hours_map.get(WEEKDAY_KEYS[local_dt.weekday()])
    if not day_window or len(day_window) != 2:
        return True
    open_t = _parse_hhmm(str(day_window[0]))
    close_t = _parse_hhmm(str(day_window[1]))
    if open_t is None or close_t is None:
        return False
    local_t = local_dt.time()
    return local_t < open_t or local_t >= close_t


def _is_price_or_discount_guardrail(reason: str | None) -> bool:
    if not reason:
        return False
    lowered = reason.lower()
    return any(kw in lowered for kw in _GUARDRAIL_KEYWORDS)


async def _resolve_dashboard_citations(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    chunk_ids: list[uuid.UUID],
) -> dict[uuid.UUID, CitationItem]:
    if not chunk_ids:
        return {}
    unique_ids = list(dict.fromkeys(chunk_ids))
    stmt = select(KnowledgeChunk).where(
        KnowledgeChunk.tenant_id == tenant_id,
        KnowledgeChunk.id.in_(unique_ids),
    )
    rows = (await db.execute(stmt)).scalars().all()
    citations: dict[uuid.UUID, CitationItem] = {}
    for row in rows:
        excerpt = row.content.strip()
        if len(excerpt) > 220:
            excerpt = excerpt[:217].rstrip() + "..."
        citations[row.id] = CitationItem(
            chunk_id=row.id,
            source_label=row.source_label,
            source_type=row.source_type,
            excerpt=excerpt,
        )
    return citations


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/{tenant_id}/overview", response_model=DashboardOverviewResponse)
async def get_dashboard_overview(
    tenant_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> DashboardOverviewResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)

    leads_res = await db.execute(select(Lead).where(Lead.tenant_id == tenant_id))
    leads = list(leads_res.scalars().all())

    msg_rows_res = await db.execute(select(Message).where(Message.tenant_id == tenant_id))
    all_messages = list(msg_rows_res.scalars().all())
    total_messages = len(all_messages)

    chunk_count_res = await db.execute(
        select(func.count(KnowledgeChunk.id)).where(
            KnowledgeChunk.tenant_id == tenant_id,
            KnowledgeChunk.is_active.is_(True),
        )
    )
    knowledge_chunks_count = int(chunk_count_res.scalar_one() or 0)

    appt_rows_res = await db.execute(
        select(Appointment).where(
            Appointment.tenant_id == tenant_id,
            Appointment.status == AppointmentStatus.CONFIRMED,
        )
    )
    all_confirmed = list(appt_rows_res.scalars().all())
    # Each sent reminder counts once (day-before and 2h are separate) (Task 7.6).
    reminders_sent = sum(
        (getattr(a, "reminder_day_before_sent_at", None) is not None)
        + (getattr(a, "reminder_2h_sent_at", None) is not None)
        for a in all_confirmed
    )
    # ROI counts only bot-made bookings: walk-ins and blocked time are excluded (Task 7.3).
    confirmed_appts = [
        a
        for a in all_confirmed
        if (getattr(a, "kind", None) or "booking") == "booking"
        and (getattr(a, "source", None) or "ai") == "ai"
    ]
    confirmed_appointments = len(confirmed_appts)

    confirmed_bookings_value = 0.0
    after_hours_bookings_count = 0
    after_hours_bookings_value = 0.0
    bookings_currency = "INR"
    for appt in confirmed_appts:
        if appt.currency:
            bookings_currency = appt.currency
        price = float(appt.quoted_price) if appt.quoted_price is not None else 0.0
        confirmed_bookings_value += price
        if _is_after_hours(appt.created_at, tenant.working_hours, tenant.timezone):
            after_hours_bookings_count += 1
            after_hours_bookings_value += price

    critic_rejected_lead_ids = {
        m.lead_id
        for m in all_messages
        if m.critic_verdict == "rejected"
    }
    critic_rejected_count = sum(1 for m in all_messages if m.critic_verdict == "rejected")
    discount_escalated_leads = sum(
        1
        for lead in leads
        if lead.state == LeadState.ESCALATED
        and lead.id not in critic_rejected_lead_ids
        and _is_price_or_discount_guardrail(lead.escalation_reason)
    )
    price_guardrails_triggered = critic_rejected_count + discount_escalated_leads

    verified_replies_count = sum(
        1
        for m in all_messages
        if m.direction != MessageDirection.INBOUND
        and m.critic_verdict == "approved"
        and bool(m.cited_chunk_ids)
    )

    stats = DashboardStats(
        total_leads=len(leads),
        booked_leads=sum(1 for lead in leads if lead.state == LeadState.BOOKED),
        escalated_leads=sum(1 for lead in leads if lead.state == LeadState.ESCALATED),
        qualifying_leads=sum(
            1
            for lead in leads
            if lead.state in (LeadState.NEW, LeadState.QUALIFYING, LeadState.SLOT_PROPOSED)
        ),
        cold_leads=sum(1 for lead in leads if lead.state == LeadState.COLD),
        total_messages=total_messages,
        knowledge_chunks_count=knowledge_chunks_count,
        confirmed_appointments=confirmed_appointments,
        confirmed_bookings_value=round(confirmed_bookings_value, 2),
        after_hours_bookings_count=after_hours_bookings_count,
        after_hours_bookings_value=round(after_hours_bookings_value, 2),
        bookings_currency=bookings_currency,
        price_guardrails_triggered=price_guardrails_triggered,
        verified_replies_count=verified_replies_count,
        reminders_sent=reminders_sent,
    )
    return DashboardOverviewResponse(tenant=serialize_tenant(tenant), stats=stats)


@router.patch("/{tenant_id}/mode", response_model=ModeUpdateResponse)
async def update_automation_mode(
    tenant_id: uuid.UUID,
    payload: ModeUpdateRequest,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> ModeUpdateResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    tenant.automation_mode = payload.automation_mode
    await db.commit()
    return ModeUpdateResponse(
        tenant_id=tenant.id,
        automation_mode=tenant.automation_mode,
    )


@router.get("/{tenant_id}/leads", response_model=list[LeadLogItem])
async def list_tenant_leads(
    tenant_id: uuid.UUID,
    state: LeadState | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> list[LeadLogItem]:
    await _get_tenant_or_404(db, tenant_id)

    stmt = select(Lead).where(Lead.tenant_id == tenant_id)
    if state is not None:
        stmt = stmt.where(Lead.state == state)
    stmt = stmt.order_by(Lead.created_at.desc()).limit(limit)

    leads_res = await db.execute(stmt)
    leads = list(leads_res.scalars().all())
    if not leads:
        return []

    lead_ids = [lead.id for lead in leads]
    counts_res = await db.execute(
        select(Message.lead_id, func.count(Message.id))
        .where(
            Message.tenant_id == tenant_id,
            Message.lead_id.in_(lead_ids),
        )
        .group_by(Message.lead_id)
    )
    count_map = {row[0]: int(row[1]) for row in counts_res.all()}

    return [
        LeadLogItem(
            id=lead.id,
            customer_phone=lead.customer_phone,
            customer_name=lead.customer_name,
            preferred_language=lead.preferred_language,
            state=lead.state,
            interested_service=lead.interested_service,
            chaser_step=lead.chaser_step,
            escalation_reason=lead.escalation_reason,
            message_count=count_map.get(lead.id, 0),
            last_customer_msg_at=lead.last_customer_msg_at,
            last_outbound_msg_at=lead.last_outbound_msg_at,
            created_at=lead.created_at,
        )
        for lead in leads
    ]


@router.get("/{tenant_id}/leads/{lead_id}/messages", response_model=list[LeadMessageItem])
async def list_lead_messages(
    tenant_id: uuid.UUID,
    lead_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> list[LeadMessageItem]:
    await _get_tenant_or_404(db, tenant_id)
    lead_res = await db.execute(
        select(Lead).where(Lead.id == lead_id, Lead.tenant_id == tenant_id)
    )
    if lead_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found.")

    msg_res = await db.execute(
        select(Message)
        .where(Message.tenant_id == tenant_id, Message.lead_id == lead_id)
        .order_by(Message.created_at.asc())
    )
    messages = list(msg_res.scalars().all())
    all_chunk_ids: list[uuid.UUID] = []
    for m in messages:
        if m.cited_chunk_ids:
            all_chunk_ids.extend(m.cited_chunk_ids)
    citation_map = await _resolve_dashboard_citations(
        db, tenant_id=tenant_id, chunk_ids=all_chunk_ids
    )
    return [
        LeadMessageItem(
            id=m.id,
            direction=m.direction,
            content=m.content,
            agent_name=m.agent_name,
            critic_verdict=m.critic_verdict,
            cited_sources=[
                citation_map[cid] for cid in (m.cited_chunk_ids or []) if cid in citation_map
            ],
            created_at=m.created_at,
        )
        for m in messages
    ]


@router.post(
    "/{tenant_id}/leads/{lead_id}/drafts/{message_id}/approve",
    response_model=LeadMessageItem,
)
async def approve_draft_message(
    tenant_id: uuid.UUID,
    lead_id: uuid.UUID,
    message_id: uuid.UUID,
    payload: DraftApproveRequest | None = None,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> LeadMessageItem:
    """Convert a DRAFT AI message into OUTBOUND (with optional owner edit)."""
    await _get_tenant_or_404(db, tenant_id)
    lead_res = await db.execute(
        select(Lead).where(Lead.id == lead_id, Lead.tenant_id == tenant_id)
    )
    lead = lead_res.scalar_one_or_none()
    if lead is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found.")

    msg_res = await db.execute(
        select(Message).where(
            Message.id == message_id,
            Message.tenant_id == tenant_id,
            Message.lead_id == lead_id,
        )
    )
    msg = msg_res.scalar_one_or_none()
    if msg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft message not found.")
    if msg.direction != MessageDirection.DRAFT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only DRAFT messages can be approved.",
        )

    if payload and payload.edited_content is not None:
        cleaned = payload.edited_content.strip()
        if not cleaned:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Edited message content cannot be empty.",
            )
        msg.content = cleaned

    msg.direction = MessageDirection.OUTBOUND
    lead.last_outbound_msg_at = datetime.now(UTC)
    await db.commit()

    citation_map = await _resolve_dashboard_citations(
        db, tenant_id=tenant_id, chunk_ids=list(msg.cited_chunk_ids or [])
    )
    return LeadMessageItem(
        id=msg.id,
        direction=msg.direction,
        content=msg.content,
        agent_name=msg.agent_name,
        critic_verdict=msg.critic_verdict,
        cited_sources=[
            citation_map[cid] for cid in (msg.cited_chunk_ids or []) if cid in citation_map
        ],
        created_at=msg.created_at,
    )


@router.post("/{tenant_id}/leads/{lead_id}/reply", response_model=OwnerReplyResponse)
async def send_owner_reply(
    tenant_id: uuid.UUID,
    lead_id: uuid.UUID,
    payload: OwnerReplyRequest,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> OwnerReplyResponse:
    """Send a direct owner reply in the Lead Inbox and optionally hand ESCALATED back to AI."""
    await _get_tenant_or_404(db, tenant_id)
    lead_res = await db.execute(
        select(Lead).where(Lead.id == lead_id, Lead.tenant_id == tenant_id)
    )
    lead = lead_res.scalar_one_or_none()
    if lead is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lead not found.")

    cleaned = payload.content.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reply content cannot be empty.",
        )

    now = datetime.now(UTC)
    outbound = Message(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        lead_id=lead.id,
        direction=MessageDirection.OUTBOUND,
        content=cleaned,
        agent_name="owner",
        critic_verdict="skipped",
        created_at=now,
    )
    db.add(outbound)
    lead.last_outbound_msg_at = now

    if payload.hand_back_to_ai and lead.state == LeadState.ESCALATED:
        transition_lead(lead, LeadState.QUALIFYING, owner_resolved=True)

    await db.commit()

    return OwnerReplyResponse(
        message=LeadMessageItem(
            id=outbound.id,
            direction=outbound.direction,
            content=outbound.content,
            agent_name=outbound.agent_name,
            critic_verdict=outbound.critic_verdict,
            created_at=outbound.created_at,
        ),
        lead_state=lead.state,
        escalation_reason=lead.escalation_reason,
    )
