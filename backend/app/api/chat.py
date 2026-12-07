"""Website Chat API endpoints (replaces WhatsApp webhook while WhatsApp is on hold)."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.schemas import ChatAttachment
from app.services.attachments import parse_attachments
from app.agents.schemas import ChatTurn
from app.core.auth import AuthClaims, require_tenant_owner
from app.core.config import Settings, get_settings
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
    PlanStatus,
    Tenant,
)
from app.core.orchestrator import OrchestratorResult, process_inbound_message
from app.core.rate_limit import SlidingWindowRateLimiter, enforce_chat_guardrails, rate_limiter
from app.core.state_machine import BillingInactiveError

router = APIRouter(prefix="/api/chat", tags=["web-chat"])

TEST_CHAT_TRIAL_LIMIT = 30
TEST_CHAT_PAID_DAILY_LIMIT = 20

OrchestratorCallable = Callable[..., Awaitable[OrchestratorResult]]


def get_orchestrator_fn() -> OrchestratorCallable:
    return process_inbound_message


def get_rate_limiter() -> SlidingWindowRateLimiter:
    return rate_limiter


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class WebChatMessageRequest(BaseModel):
    customer_phone: str = Field(min_length=3, max_length=64)
    customer_name: str | None = Field(default=None, max_length=120)
    message: str = Field(min_length=1, max_length=2000)


class ChatCitationItem(BaseModel):
    chunk_id: uuid.UUID
    source_label: str
    source_type: str = "manual"
    excerpt: str


class WebChatMessageItem(BaseModel):
    id: uuid.UUID
    direction: MessageDirection
    content: str
    agent_name: str | None = None
    critic_verdict: str | None = None
    cited_sources: list[ChatCitationItem] = Field(default_factory=list)
    attachments: list[ChatAttachment] = Field(default_factory=list)
    created_at: datetime | None = None


class WebChatAppointmentSummary(BaseModel):
    id: uuid.UUID
    service_name: str
    start_time: datetime
    end_time: datetime
    status: AppointmentStatus
    quoted_price: float | None = None
    currency: str = "INR"


class WebChatSlotItem(BaseModel):
    start_iso: str
    end_iso: str


class WebChatMessageResponse(BaseModel):
    tenant_id: uuid.UUID
    lead_id: uuid.UUID
    customer_phone: str
    customer_name: str | None = None
    preferred_language: str
    status: Literal["replied", "escalated", "skipped_paused"]
    reply_text: str | None = None
    lead_state: LeadState
    source_agent: str | None = None
    critic_verdict: Literal["approved", "rejected", "skipped"]
    automation_mode: AutomationMode
    interested_service: str | None = None
    escalation_reason: str | None = None
    proposed_slots: list[WebChatSlotItem] = Field(default_factory=list)
    appointment: WebChatAppointmentSummary | None = None
    cited_sources: list[ChatCitationItem] = Field(default_factory=list)
    messages: list[WebChatMessageItem] = Field(default_factory=list)
    test_messages_used: int = 0
    test_messages_limit: int = TEST_CHAT_TRIAL_LIMIT


class WebChatHistoryResponse(BaseModel):
    tenant_id: uuid.UUID
    lead_id: uuid.UUID | None = None
    customer_phone: str
    customer_name: str | None = None
    preferred_language: str = "en"
    lead_state: LeadState = LeadState.NEW
    interested_service: str | None = None
    escalation_reason: str | None = None
    automation_mode: AutomationMode
    proposed_slots: list[WebChatSlotItem] = Field(default_factory=list)
    appointment: WebChatAppointmentSummary | None = None
    cited_sources: list[ChatCitationItem] = Field(default_factory=list)
    messages: list[WebChatMessageItem] = Field(default_factory=list)
    test_messages_used: int = 0
    test_messages_limit: int = TEST_CHAT_TRIAL_LIMIT


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _test_chat_usage(db: AsyncSession, tenant: Tenant) -> tuple[int, int]:
    """Return `(used_inbound_messages, limit)` for owner Test Chat."""
    stmt = (
        select(func.count(Message.id))
        .join(Lead, Message.lead_id == Lead.id)
        .where(
            Message.tenant_id == tenant.id,
            Lead.is_test.is_(True),
            Message.direction == MessageDirection.INBOUND,
        )
    )
    if tenant.plan_status == PlanStatus.TRIAL:
        limit = TEST_CHAT_TRIAL_LIMIT
    else:
        limit = TEST_CHAT_PAID_DAILY_LIMIT
        day_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        stmt = stmt.where(Message.created_at >= day_start)
    used = int((await db.execute(stmt)).scalar_one() or 0)
    return used, limit


async def _get_tenant_or_404(db: AsyncSession, tenant_id: uuid.UUID) -> Tenant:
    result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = result.scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant not found.")
    return tenant


async def _load_recent_history(
    db: AsyncSession, *, tenant_id: uuid.UUID, lead_id: uuid.UUID, limit: int = 8
) -> list[ChatTurn]:
    stmt = (
        select(Message)
        .where(Message.tenant_id == tenant_id, Message.lead_id == lead_id)
        .order_by(Message.created_at.desc())
        .limit(limit)
    )
    rows = list((await db.execute(stmt)).scalars().all())
    rows.reverse()
    return [
        ChatTurn(
            role="customer" if row.direction == MessageDirection.INBOUND else "assistant",
            content=row.content,
        )
        for row in rows
    ]


async def _resolve_chat_citations(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    chunk_ids: list[uuid.UUID],
) -> dict[uuid.UUID, ChatCitationItem]:
    if not chunk_ids:
        return {}
    unique_ids = list(dict.fromkeys(chunk_ids))
    stmt = select(KnowledgeChunk).where(
        KnowledgeChunk.tenant_id == tenant_id,
        KnowledgeChunk.id.in_(unique_ids),
    )
    rows = (await db.execute(stmt)).scalars().all()
    citations: dict[uuid.UUID, ChatCitationItem] = {}
    for row in rows:
        excerpt = row.content.strip()
        if len(excerpt) > 220:
            excerpt = excerpt[:217].rstrip() + "..."
        citations[row.id] = ChatCitationItem(
            chunk_id=row.id,
            source_label=row.source_label,
            source_type=row.source_type,
            excerpt=excerpt,
        )
    return citations


async def _list_lead_messages(
    db: AsyncSession, *, tenant_id: uuid.UUID, lead_id: uuid.UUID
) -> list[WebChatMessageItem]:
    stmt = (
        select(Message)
        .where(Message.tenant_id == tenant_id, Message.lead_id == lead_id)
        .order_by(Message.created_at.asc())
    )
    rows = list((await db.execute(stmt)).scalars().all())
    all_chunk_ids: list[uuid.UUID] = []
    for m in rows:
        if m.cited_chunk_ids:
            all_chunk_ids.extend(m.cited_chunk_ids)
    citation_map = await _resolve_chat_citations(db, tenant_id=tenant_id, chunk_ids=all_chunk_ids)
    return [
        WebChatMessageItem(
            id=m.id,
            direction=m.direction,
            content=m.content,
            agent_name=m.agent_name,
            critic_verdict=m.critic_verdict,
            cited_sources=[
                citation_map[cid] for cid in (m.cited_chunk_ids or []) if cid in citation_map
            ],
            attachments=parse_attachments(getattr(m, "attachments", None)),
            created_at=m.created_at,
        )
        for m in rows
    ]


async def _get_latest_appointment(
    db: AsyncSession, *, tenant_id: uuid.UUID, lead_id: uuid.UUID
) -> WebChatAppointmentSummary | None:
    stmt = (
        select(Appointment)
        .where(
            Appointment.tenant_id == tenant_id,
            Appointment.lead_id == lead_id,
            Appointment.status == AppointmentStatus.CONFIRMED,
        )
        .order_by(Appointment.created_at.desc())
        .limit(1)
    )
    appt = (await db.execute(stmt)).scalar_one_or_none()
    if appt is None:
        return None
    return WebChatAppointmentSummary(
        id=appt.id,
        service_name=appt.service_name,
        start_time=appt.start_time,
        end_time=appt.end_time,
        status=appt.status,
        quoted_price=float(appt.quoted_price) if appt.quoted_price is not None else None,
        currency=appt.currency,
    )


def _serialize_slots(raw: list[dict[str, object]] | None) -> list[WebChatSlotItem]:
    slots: list[WebChatSlotItem] = []
    for item in raw or []:
        start = item.get("start_iso")
        end = item.get("end_iso")
        if isinstance(start, str) and isinstance(end, str):
            slots.append(WebChatSlotItem(start_iso=start, end_iso=end))
    return slots


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/{tenant_id}/history", response_model=WebChatHistoryResponse)
async def get_web_chat_history(
    tenant_id: uuid.UUID,
    customer_phone: str = Query(..., min_length=3, max_length=64),
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> WebChatHistoryResponse:
    """Return existing conversation messages and lead state for a website visitor."""
    tenant = await _get_tenant_or_404(db, tenant_id)
    normalized_phone = customer_phone.strip()

    lead_res = await db.execute(
        select(Lead).where(
            Lead.tenant_id == tenant.id,
            Lead.customer_phone == normalized_phone,
        )
    )
    lead = lead_res.scalar_one_or_none()
    used_test, limit_test = await _test_chat_usage(db, tenant)
    if lead is None:
        return WebChatHistoryResponse(
            tenant_id=tenant.id,
            customer_phone=normalized_phone,
            automation_mode=tenant.automation_mode,
            test_messages_used=used_test,
            test_messages_limit=limit_test,
        )

    messages = await _list_lead_messages(db, tenant_id=tenant.id, lead_id=lead.id)
    appt = await _get_latest_appointment(db, tenant_id=tenant.id, lead_id=lead.id)
    return WebChatHistoryResponse(
        tenant_id=tenant.id,
        lead_id=lead.id,
        customer_phone=lead.customer_phone,
        customer_name=lead.customer_name,
        preferred_language=lead.preferred_language or "en",
        lead_state=lead.state,
        interested_service=lead.interested_service,
        escalation_reason=lead.escalation_reason,
        automation_mode=tenant.automation_mode,
        proposed_slots=_serialize_slots(lead.proposed_slots),
        appointment=appt,
        messages=messages,
        test_messages_used=used_test,
        test_messages_limit=limit_test,
    )


@router.delete("/{tenant_id}/history")
async def reset_web_chat_history(
    tenant_id: uuid.UUID,
    customer_phone: str = Query(..., min_length=3, max_length=64),
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> dict[str, Any]:
    """Archive a test chat thread so the owner can re-test cleanly without resetting usage counters."""
    tenant = await _get_tenant_or_404(db, tenant_id)
    normalized_phone = customer_phone.strip()
    lead_res = await db.execute(
        select(Lead).where(
            Lead.tenant_id == tenant.id,
            Lead.customer_phone == normalized_phone,
            Lead.is_test.is_(True),
        )
    )
    lead = lead_res.scalar_one_or_none()
    if lead is not None:
        # Soft-archive instead of deleting so test Message rows remain for quota & token metering.
        lead.customer_phone = f"archived_test:{lead.id}"
        lead.state = LeadState.NEW
        lead.proposed_slots = []
        await db.commit()
    return {"status": "reset", "deleted": lead is not None}


@router.post("/{tenant_id}/messages", response_model=WebChatMessageResponse)
async def send_web_chat_message(
    tenant_id: uuid.UUID,
    payload: WebChatMessageRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    limiter: SlidingWindowRateLimiter = Depends(get_rate_limiter),
    orchestrator_fn: OrchestratorCallable = Depends(get_orchestrator_fn),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> WebChatMessageResponse:
    """Process an inbound website chat message through the deterministic multi-agent pipeline."""
    tenant = await _get_tenant_or_404(db, tenant_id)
    await enforce_chat_guardrails(
        db,
        tenant=tenant,
        request=request,
        settings=settings,
        limiter=limiter,
    )
    used_test, limit_test = await _test_chat_usage(db, tenant)
    if used_test >= limit_test:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Test chat limit reached ({used_test}/{limit_test} messages). "
                "Share your live customer link or upgrade to continue."
            ),
        )
    normalized_phone = payload.customer_phone.strip()
    cleaned_name = payload.customer_name.strip() if payload.customer_name else None
    text_body = payload.message.strip()
    if not text_body:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Message cannot be empty.",
        )

    lead_res = await db.execute(
        select(Lead).where(
            Lead.tenant_id == tenant.id,
            Lead.customer_phone == normalized_phone,
        )
    )
    lead = lead_res.scalar_one_or_none()
    if lead is None:
        lead = Lead(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            customer_phone=normalized_phone,
            customer_name=cleaned_name,
            preferred_language="en",
            state=LeadState.NEW,
            proposed_slots=[],
            is_test=True,
        )
        db.add(lead)
        await db.flush()
    else:
        if not lead.is_test:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This phone number belongs to a live customer conversation. Use a test phone number in Test Chat.",
            )
        if cleaned_name and not lead.customer_name:
            lead.customer_name = cleaned_name

    history = await _load_recent_history(db, tenant_id=tenant.id, lead_id=lead.id)

    inbound_row = Message(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        lead_id=lead.id,
        direction=MessageDirection.INBOUND,
        content=text_body,
    )
    db.add(inbound_row)
    await db.flush()

    try:
        result = await orchestrator_fn(
            db,
            tenant=tenant,
            lead=lead,
            message_text=text_body,
            recent_history=history,
        )
    except BillingInactiveError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=str(exc),
        ) from exc

    await db.commit()

    messages = await _list_lead_messages(db, tenant_id=tenant.id, lead_id=lead.id)
    appt = await _get_latest_appointment(db, tenant_id=tenant.id, lead_id=lead.id)
    latest_citations: list[ChatCitationItem] = []
    for msg in reversed(messages):
        if msg.direction != MessageDirection.INBOUND:
            latest_citations = msg.cited_sources
            break

    return WebChatMessageResponse(
        tenant_id=tenant.id,
        lead_id=lead.id,
        customer_phone=lead.customer_phone,
        customer_name=lead.customer_name,
        preferred_language=lead.preferred_language or "en",
        status=result.status,
        reply_text=result.reply_text,
        lead_state=result.lead_state,
        source_agent=result.source_agent,
        critic_verdict=result.critic_verdict,
        automation_mode=tenant.automation_mode,
        interested_service=lead.interested_service,
        escalation_reason=lead.escalation_reason,
        proposed_slots=_serialize_slots(lead.proposed_slots),
        appointment=appt,
        cited_sources=latest_citations,
        messages=messages,
        test_messages_used=used_test + 1,
        test_messages_limit=limit_test,
    )
