"""Public Customer Booking & Chat API endpoints (Task 5.2).

Strict security boundaries:
- `GET /api/public/{slug}` exposes ONLY public-safe business info (never owner email,
  phone, password hash, OAuth tokens, or billing details).
- `GET /api/public/{slug}/history` and `POST /api/public/{slug}/messages` require a
  signed Visitor Session Token scoped strictly to `(tenant_id, visitor_id, slug)` and
  enforce per-IP/per-tenant rate limits + monthly LLM token cap.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.schemas import ChatAttachment
from app.services.attachments import parse_attachments
from app.agents.schemas import ChatTurn
from app.core.auth import VisitorClaims, require_visitor_session
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.services.business_profile import (
    booking_on,
    location_point,
    normalize_business_type,
    products_on,
)
from app.core.models import (
    Appointment,
    AppointmentStatus,
    KnowledgeChunk,
    Lead,
    LeadState,
    Message,
    MessageDirection,
    Tenant,
)
from app.core.orchestrator import OrchestratorResult, process_inbound_message
from app.core.phone import effective_contact_phone, normalize_phone
from app.core.rate_limit import (
    SlidingWindowRateLimiter,
    enforce_chat_guardrails,
    extract_client_ip,
    rate_limiter,
)
from app.core.state_machine import BillingInactiveError
from app.services.llm_client import AllProvidersFailedError
from app.services.notify import (
    OwnerEmail,
    build_booking_email,
    build_escalation_email,
    email_configured,
    send_owner_email,
)

router = APIRouter(prefix="/api/public", tags=["public-chat"])

OrchestratorCallable = Callable[..., Awaitable[OrchestratorResult]]


def get_public_orchestrator_fn() -> OrchestratorCallable:
    return process_inbound_message


def get_public_rate_limiter() -> SlidingWindowRateLimiter:
    return rate_limiter


# ---------------------------------------------------------------------------
# Public-Safe Schemas
# ---------------------------------------------------------------------------


class PublicBusinessProfile(BaseModel):
    slug: str
    business_name: str
    business_category: str
    timezone: str
    working_hours: dict[str, Any] = Field(default_factory=dict)
    welcome_message: str
    business_type: str = "services"
    booking_enabled: bool = True
    products_enabled: bool = False
    website_url: str | None = None
    location: dict[str, Any] | None = None


def _welcome_message(tenant: Tenant) -> str:
    name = tenant.business_name
    booking = booking_on(tenant)
    if products_on(tenant) and not booking:
        return f"Hi! Welcome to {name}. Ask about our products, prices, or where to find us."
    if products_on(tenant):
        return f"Hi! Welcome to {name}. Ask about our menu or products, prices, or book a visit."
    if booking:
        return (
            f"Hi! Welcome to {name}. Ask about services, verified prices, "
            "or book an appointment in English, Hindi, or Marathi."
        )
    return f"Hi! Welcome to {name}. Ask us anything about our business."


class PublicCitationItem(BaseModel):
    chunk_id: uuid.UUID
    source_label: str
    source_type: str = "manual"
    excerpt: str


class PublicChatMessageItem(BaseModel):
    id: uuid.UUID
    direction: MessageDirection
    content: str
    sender: str = "customer"  # "customer" | "ai" | "owner"
    cited_sources: list[PublicCitationItem] = Field(default_factory=list)
    attachments: list[ChatAttachment] = Field(default_factory=list)
    created_at: datetime | None = None


class PublicChatSlotItem(BaseModel):
    start_iso: str
    end_iso: str


class PublicAppointmentSummary(BaseModel):
    id: uuid.UUID
    service_name: str
    start_time: datetime
    end_time: datetime
    status: AppointmentStatus
    quoted_price: float | None = None
    currency: str = "INR"


class PublicChatMessageRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    customer_name: str | None = Field(default=None, max_length=120)
    customer_phone: str | None = Field(default=None, max_length=32)


class PublicChatMessageResponse(BaseModel):
    slug: str
    visitor_id: str
    customer_name: str | None = None
    contact_phone: str | None = None
    needs_contact: bool = False
    owner_notified: bool = False
    preferred_language: str
    status: Literal["replied", "escalated", "skipped_paused"]
    reply_text: str | None = None
    lead_state: LeadState
    interested_service: str | None = None
    proposed_slots: list[PublicChatSlotItem] = Field(default_factory=list)
    appointment: PublicAppointmentSummary | None = None
    cited_sources: list[PublicCitationItem] = Field(default_factory=list)
    messages: list[PublicChatMessageItem] = Field(default_factory=list)


class PublicChatHistoryResponse(BaseModel):
    slug: str
    visitor_id: str
    customer_name: str | None = None
    contact_phone: str | None = None
    owner_notified: bool = False
    preferred_language: str = "en"
    lead_state: LeadState = LeadState.NEW
    interested_service: str | None = None
    proposed_slots: list[PublicChatSlotItem] = Field(default_factory=list)
    appointment: PublicAppointmentSummary | None = None
    messages: list[PublicChatMessageItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _get_tenant_by_slug_or_404(db: AsyncSession, slug: str) -> Tenant:
    normalized = slug.strip().lower()
    res = await db.execute(select(Tenant).where(Tenant.public_slug == normalized))
    tenant = res.scalar_one_or_none()
    if tenant is None or tenant.public_slug != normalized:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Business not found.")
    return tenant


def _serialize_slots(raw: list[dict[str, object]] | None) -> list[PublicChatSlotItem]:
    slots: list[PublicChatSlotItem] = []
    for item in raw or []:
        start = item.get("start_iso")
        end = item.get("end_iso")
        if isinstance(start, str) and isinstance(end, str):
            slots.append(PublicChatSlotItem(start_iso=start, end_iso=end))
    return slots


async def _resolve_citations(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    chunk_ids: list[uuid.UUID],
) -> dict[uuid.UUID, PublicCitationItem]:
    if not chunk_ids:
        return {}
    unique_ids = list(dict.fromkeys(chunk_ids))
    stmt = select(KnowledgeChunk).where(
        KnowledgeChunk.tenant_id == tenant_id,
        KnowledgeChunk.id.in_(unique_ids),
    )
    rows = (await db.execute(stmt)).scalars().all()
    citations: dict[uuid.UUID, PublicCitationItem] = {}
    for row in rows:
        excerpt = row.content.strip()
        if len(excerpt) > 220:
            excerpt = excerpt[:217].rstrip() + "..."
        citations[row.id] = PublicCitationItem(
            chunk_id=row.id,
            source_label=row.source_label,
            source_type=row.source_type,
            excerpt=excerpt,
        )
    return citations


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


async def _list_public_messages(
    db: AsyncSession, *, tenant_id: uuid.UUID, lead_id: uuid.UUID
) -> list[PublicChatMessageItem]:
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
    citation_map = await _resolve_citations(db, tenant_id=tenant_id, chunk_ids=all_chunk_ids)

    items: list[PublicChatMessageItem] = []
    for m in rows:
        cited = [citation_map[cid] for cid in (m.cited_chunk_ids or []) if cid in citation_map]
        items.append(
            PublicChatMessageItem(
                id=m.id,
                direction=m.direction,
                content=m.content,
                sender=(
                    "customer"
                    if m.direction == MessageDirection.INBOUND
                    else "owner"
                    if m.agent_name == "owner"
                    else "ai"
                ),
                cited_sources=cited,
                attachments=parse_attachments(getattr(m, "attachments", None)),
                created_at=m.created_at,
            )
        )
    return items


async def _get_latest_appointment(
    db: AsyncSession, *, tenant_id: uuid.UUID, lead_id: uuid.UUID
) -> PublicAppointmentSummary | None:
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
    return PublicAppointmentSummary(
        id=appt.id,
        service_name=appt.service_name,
        start_time=appt.start_time,
        end_time=appt.end_time,
        status=appt.status,
        quoted_price=float(appt.quoted_price) if appt.quoted_price is not None else None,
        currency=appt.currency,
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/{slug}", response_model=PublicBusinessProfile)
async def get_public_business_profile(
    slug: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    limiter: SlidingWindowRateLimiter = Depends(get_public_rate_limiter),
) -> PublicBusinessProfile:
    """Return strictly public-safe business info for `/b/[slug]` and `/embed/[slug]`."""
    allowed, retry_after = limiter.check(
        f"pub-profile:{extract_client_ip(request, settings=settings)}",
        limit=60,
        window_seconds=60.0,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please wait a moment.",
            headers={"Retry-After": str(retry_after)},
        )
    tenant = await _get_tenant_by_slug_or_404(db, slug)
    return PublicBusinessProfile(
        slug=tenant.public_slug or slug.strip().lower(),
        business_name=tenant.business_name,
        business_category=tenant.business_category,
        timezone=tenant.timezone,
        working_hours=tenant.working_hours or {},
        welcome_message=_welcome_message(tenant),
        business_type=normalize_business_type(getattr(tenant, "business_type", None)),
        booking_enabled=booking_on(tenant),
        products_enabled=products_on(tenant),
        website_url=getattr(tenant, "website_url", None),
        location=(
            {"latitude": point[0], "longitude": point[1], "address": tenant.address}
            if (point := location_point(tenant))
            else None
        ),
    )


@router.get("/{slug}/history", response_model=PublicChatHistoryResponse)
async def get_public_chat_history(
    slug: str,
    request: Request,
    visitor: VisitorClaims = Depends(require_visitor_session),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    limiter: SlidingWindowRateLimiter = Depends(get_public_rate_limiter),
) -> PublicChatHistoryResponse:
    """Return conversation history strictly scoped to the signed Visitor Session Token."""
    allowed, retry_after = limiter.check(
        f"pub-history:{extract_client_ip(request, settings=settings)}",
        limit=60,
        window_seconds=60.0,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please wait a moment.",
            headers={"Retry-After": str(retry_after)},
        )
    tenant = await _get_tenant_by_slug_or_404(db, slug)
    if visitor.tenant_id != tenant.id or not visitor.visitor_id.startswith("web_"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Visitor session does not match this business.",
        )

    lead_res = await db.execute(
        select(Lead).where(
            Lead.tenant_id == tenant.id,
            Lead.customer_phone == visitor.visitor_id,
        )
    )
    lead = lead_res.scalar_one_or_none()
    if lead is None:
        return PublicChatHistoryResponse(
            slug=tenant.public_slug or slug,
            visitor_id=visitor.visitor_id,
        )

    messages = await _list_public_messages(db, tenant_id=tenant.id, lead_id=lead.id)
    appt = await _get_latest_appointment(db, tenant_id=tenant.id, lead_id=lead.id)
    return PublicChatHistoryResponse(
        slug=tenant.public_slug or slug,
        visitor_id=visitor.visitor_id,
        customer_name=lead.customer_name,
        contact_phone=effective_contact_phone(lead),
        owner_notified=lead.state == LeadState.ESCALATED and email_configured(settings),
        preferred_language=lead.preferred_language or "en",
        lead_state=lead.state,
        interested_service=lead.interested_service,
        proposed_slots=_serialize_slots(lead.proposed_slots),
        appointment=appt,
        messages=messages,
    )


@router.post("/{slug}/messages", response_model=PublicChatMessageResponse)
async def send_public_chat_message(
    slug: str,
    payload: PublicChatMessageRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    visitor: VisitorClaims = Depends(require_visitor_session),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    limiter: SlidingWindowRateLimiter = Depends(get_public_rate_limiter),
    orchestrator_fn: OrchestratorCallable = Depends(get_public_orchestrator_fn),
) -> PublicChatMessageResponse:
    """Process a public customer message through the deterministic multi-agent pipeline."""
    tenant = await _get_tenant_by_slug_or_404(db, slug)
    if visitor.tenant_id != tenant.id or not visitor.visitor_id.startswith("web_"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Visitor session does not match this business.",
        )

    v_allowed, v_retry = limiter.check(
        f"pub-visitor-hr:{tenant.id}:{visitor.visitor_id}",
        limit=60,
        window_seconds=3600.0,
    )
    if not v_allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Hourly message limit reached for this chat session.",
            headers={"Retry-After": str(v_retry)},
        )

    await enforce_chat_guardrails(
        db,
        tenant=tenant,
        request=request,
        settings=settings,
        limiter=limiter,
    )

    text_body = payload.message.strip()
    if not text_body:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Message cannot be empty.",
        )
    cleaned_name = (payload.customer_name or "").strip() or None
    raw_phone = (payload.customer_phone or "").strip()
    contact_phone = normalize_phone(raw_phone) if raw_phone else None
    if raw_phone and contact_phone is None:
        raise HTTPException(
            status_code=422,
            detail="Enter a valid mobile number.",
        )

    lead_res = await db.execute(
        select(Lead).where(
            Lead.tenant_id == tenant.id,
            Lead.customer_phone == visitor.visitor_id,
        )
    )
    lead = lead_res.scalar_one_or_none()
    if lead is None:
        lead = Lead(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            customer_phone=visitor.visitor_id,
            customer_name=cleaned_name,
            contact_phone=contact_phone,
            preferred_language="en",
            state=LeadState.NEW,
            proposed_slots=[],
        )
        db.add(lead)
        await db.flush()
    else:
        if cleaned_name and (contact_phone or not lead.customer_name):
            # The contact form (name + phone) is an explicit correction; a bare name only fills a gap.
            lead.customer_name = cleaned_name
        if contact_phone:
            lead.contact_phone = contact_phone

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

    pending_emails: list[OwnerEmail] = []
    notify_enabled = email_configured(settings)

    async def _escalation_hook(t: Tenant, l: Lead, reason: str) -> None:
        if notify_enabled:
            pending_emails.append(
                build_escalation_email(
                    tenant=t, lead=l, reason=reason, last_customer_message=text_body
                )
            )

    try:
        result = await orchestrator_fn(
            db,
            tenant=tenant,
            lead=lead,
            message_text=text_body,
            recent_history=history,
            escalation_hook=_escalation_hook,
        )
    except BillingInactiveError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=str(exc),
        ) from exc
    except AllProvidersFailedError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Our assistant is very busy right now. Please try again in a few seconds.",
        ) from exc

    owner_notified = bool(pending_emails)
    if result.appointment is not None and notify_enabled:
        pending_emails.append(
            build_booking_email(tenant=tenant, lead=lead, appointment=result.appointment)
        )
    if lead.state == LeadState.ESCALATED and result.status == "skipped_paused":
        # Owner was already alerted when this lead first escalated.
        owner_notified = notify_enabled
    response_contact_phone = effective_contact_phone(lead)

    await db.commit()
    for email in pending_emails:
        background_tasks.add_task(send_owner_email, email, settings=settings)

    messages = await _list_public_messages(db, tenant_id=tenant.id, lead_id=lead.id)
    appt = await _get_latest_appointment(db, tenant_id=tenant.id, lead_id=lead.id)
    latest_citations: list[PublicCitationItem] = []
    for msg in reversed(messages):
        if msg.direction != MessageDirection.INBOUND:
            latest_citations = msg.cited_sources
            break

    return PublicChatMessageResponse(
        slug=tenant.public_slug or slug,
        visitor_id=visitor.visitor_id,
        customer_name=lead.customer_name,
        contact_phone=response_contact_phone,
        needs_contact=result.needs_contact,
        owner_notified=owner_notified,
        preferred_language=lead.preferred_language or "en",
        status=result.status,
        reply_text=result.reply_text,
        lead_state=result.lead_state,
        interested_service=lead.interested_service,
        proposed_slots=_serialize_slots(lead.proposed_slots),
        appointment=appt,
        cited_sources=latest_citations,
        messages=messages,
    )
