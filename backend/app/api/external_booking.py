"""External Website Booking API (/api/v1/booking/*) and Return-URL Validation.

Allows any website connected via OAuth 2.1 (`zl_pk_...`) to render a booking form
(Time Slots or Token Queue) directly on its own pages, then hand the visitor off
to ZeroLeak (`/q/{slug}` or `/b/{slug}`) for full details, live queue updates,
and AI chat, while reception manages everything on ZeroLeak.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    status,
)
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.connect import hash_token, normalize_origin
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import (
    Appointment,
    AppointmentStatus,
    Lead,
    LeadState,
    PlanStatus,
    Tenant,
    WebsiteConnection,
)
from app.core.phone import normalize_phone
from app.core.rate_limit import extract_client_ip, rate_limiter
from app.services.business_profile import booking_on
from app.services.gcal import (
    _parse_iso,
    db_busy_intervals,
    find_duplicate_appointment_for_phone,
    find_local_available_slots,
    resolve_service_duration,
    slot_has_room,
    tenant_capacity,
)
from app.services.notify import build_booking_email, email_configured, send_owner_email
from app.services.queue import (
    compute_queue_est_wait,
    find_active_token_for_phone,
    get_queue_snapshot,
    request_token,
    resolve_active_session,
    tenant_local_date,
)

router = APIRouter(prefix="/api/v1/booking", tags=["external-booking"])
public_return_router = APIRouter(prefix="/api/public", tags=["public-return"])

_BLOCKED_PLAN_STATUSES = {
    PlanStatus.PAST_DUE,
    PlanStatus.CANCELLED,
    PlanStatus.EXPIRED,
}


# ---------------------------------------------------------------------------
# Auth & Origin Dependency
# ---------------------------------------------------------------------------


def _extract_publishable_key(
    x_zeroleak_key: str | None,
    authorization: str | None,
) -> str | None:
    if x_zeroleak_key and x_zeroleak_key.strip():
        return x_zeroleak_key.strip()
    if authorization and authorization.lower().startswith("bearer "):
        candidate = authorization[7:].strip()
        if candidate.startswith("zl_pk_"):
            return candidate
    return None


async def require_website_connection(
    request: Request,
    x_zeroleak_key: str | None = Header(default=None, alias="X-ZeroLeak-Key"),
    authorization: str | None = Header(default=None, alias="Authorization"),
    db: AsyncSession = Depends(get_db),
) -> tuple[Tenant, WebsiteConnection]:
    raw_key = _extract_publishable_key(x_zeroleak_key, authorization)
    if not raw_key or not raw_key.startswith("zl_pk_"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid ZeroLeak publishable key.",
        )

    conn = (
        await db.execute(
            select(WebsiteConnection).where(
                WebsiteConnection.publishable_key_hash == hash_token(raw_key),
                WebsiteConnection.is_active.is_(True),
                WebsiteConnection.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if conn is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Website connection is invalid or has been revoked.",
        )

    origin_header = (request.headers.get("origin") or "").strip()
    if origin_header:
        try:
            normalized_req_origin = normalize_origin(origin_header)
        except HTTPException:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Origin not allowed for this key.",
            )
        if normalized_req_origin != conn.origin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Origin not allowed for this key.",
            )

    tenant = (
        await db.execute(select(Tenant).where(Tenant.id == conn.tenant_id))
    ).scalar_one_or_none()
    if tenant is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Business account not found.",
        )
    if getattr(tenant, "is_suspended", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This business account is currently suspended.",
        )
    if tenant.plan_status in _BLOCKED_PLAN_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Booking is unavailable because the business subscription is inactive.",
        )

    conn.last_used_at = datetime.now(UTC)
    return tenant, conn


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class ExternalServiceItem(BaseModel):
    service_keyword: str
    duration_minutes: int


class ExternalQueueSessionItem(BaseModel):
    key: str
    label: str
    start: str
    end: str
    max_tokens: int = 40


class ExternalQueueSummary(BaseModel):
    session_key: str
    session_label: str
    sessions: list[ExternalQueueSessionItem]
    now_serving_number: int | None = None
    waiting_count: int
    est_wait_minutes: int
    avg_token_minutes: int
    queue_paused: bool


class ExternalBookingConfigResponse(BaseModel):
    business_name: str
    public_slug: str
    booking_enabled: bool
    booking_mode: str
    timezone: str
    working_hours: dict[str, Any] = Field(default_factory=dict)
    services: list[ExternalServiceItem] = Field(default_factory=list)
    queue_summary: ExternalQueueSummary | None = None
    more_info_url: str
    queue_url: str
    chat_url: str


class ExternalSlotItem(BaseModel):
    start_iso: str
    end_iso: str


class ExternalSlotsResponse(BaseModel):
    timezone: str
    duration_minutes: int
    slots: list[ExternalSlotItem] = Field(default_factory=list)


class ExternalAppointmentRequest(BaseModel):
    customer_name: str = Field(..., min_length=1, max_length=120)
    customer_phone: str = Field(..., min_length=6, max_length=32)
    start_iso: str = Field(..., min_length=10, max_length=64)
    service_name: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=1000)


class ExternalAppointmentResponse(BaseModel):
    appointment_id: uuid.UUID
    status: str
    service_name: str
    start_time: datetime
    end_time: datetime
    more_info_url: str


class ExternalTokenRequest(BaseModel):
    customer_name: str = Field(..., min_length=1, max_length=120)
    customer_phone: str = Field(..., min_length=6, max_length=32)
    session_key: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=500)
    duration_minutes: int | None = Field(default=None, ge=5, le=240)


class ExternalTokenResponse(BaseModel):
    token_id: uuid.UUID
    status: str
    token_number: int | None = None
    session_key: str
    session_label: str
    queue_date: str
    more_info_url: str


class ValidateReturnResponse(BaseModel):
    allowed: bool
    url: str | None = None
    site_name: str | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _build_zeroleak_urls(
    settings: Settings,
    tenant: Tenant,
    origin: str,
) -> tuple[str, str, str]:
    web_base = settings.web_base_url.rstrip("/")
    slug = tenant.public_slug or str(tenant.id)
    ret = quote(origin, safe="")
    chat_url = f"{web_base}/b/{quote(slug, safe='')}?return_url={ret}"
    queue_url = f"{web_base}/q/{quote(slug, safe='')}?return_url={ret}"
    mode = getattr(tenant, "booking_mode", "time_slots") or "time_slots"
    more_info_url = queue_url if mode == "token_queue" else chat_url
    return more_info_url, queue_url, chat_url


async def _upsert_website_lead(
    db: AsyncSession,
    tenant: Tenant,
    *,
    customer_name: str,
    phone: str,
    service_name: str | None = None,
) -> Lead:
    stmt = select(Lead).where(
        Lead.tenant_id == tenant.id,
        Lead.customer_phone == phone,
    )
    lead = (await db.execute(stmt)).scalar_one_or_none()
    if lead is None:
        lead = Lead(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            customer_phone=phone,
            contact_phone=phone,
            customer_name=customer_name.strip(),
            state=LeadState.BOOKED,
            interested_service=service_name,
        )
        db.add(lead)
        await db.flush()
    else:
        if customer_name.strip():
            lead.customer_name = customer_name.strip()
        if not lead.contact_phone:
            lead.contact_phone = phone
        lead.state = LeadState.BOOKED
        if service_name:
            lead.interested_service = service_name
    return lead


# ---------------------------------------------------------------------------
# External Booking Endpoints (/api/v1/booking/*)
# ---------------------------------------------------------------------------


@router.get("/config", response_model=ExternalBookingConfigResponse)
async def get_external_booking_config(
    auth: tuple[Tenant, WebsiteConnection] = Depends(require_website_connection),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ExternalBookingConfigResponse:
    tenant, conn = auth
    await db.commit()  # persist last_used_at

    mode = getattr(tenant, "booking_mode", "time_slots") or "time_slots"
    more_info_url, queue_url, chat_url = _build_zeroleak_urls(
        settings, tenant, conn.origin
    )

    services: list[ExternalServiceItem] = []
    for item in getattr(tenant, "service_catalog", None) or []:
        if isinstance(item, dict) and item.get("service_keyword"):
            try:
                mins = int(item.get("duration_minutes") or 30)
            except (TypeError, ValueError):
                mins = 30
            services.append(
                ExternalServiceItem(
                    service_keyword=str(item["service_keyword"]),
                    duration_minutes=max(5, mins),
                )
            )

    queue_summary: ExternalQueueSummary | None = None
    if mode == "token_queue" and booking_on(tenant):
        snap = await get_queue_snapshot(db, tenant)
        queue_summary = ExternalQueueSummary(
            session_key=snap.session_key,
            session_label=snap.session_label,
            sessions=[ExternalQueueSessionItem(**s) for s in snap.sessions],
            now_serving_number=snap.now_serving.token_number if snap.now_serving else None,
            waiting_count=len(snap.waiting),
            est_wait_minutes=compute_queue_est_wait(snap),
            avg_token_minutes=snap.avg_token_minutes,
            queue_paused=snap.queue_paused,
        )

    return ExternalBookingConfigResponse(
        business_name=tenant.business_name,
        public_slug=tenant.public_slug or str(tenant.id),
        booking_enabled=booking_on(tenant),
        booking_mode=mode,
        timezone=tenant.timezone or "Asia/Kolkata",
        working_hours=dict(tenant.working_hours or {}),
        services=services,
        queue_summary=queue_summary,
        more_info_url=more_info_url,
        queue_url=queue_url,
        chat_url=chat_url,
    )


@router.get("/slots", response_model=ExternalSlotsResponse)
async def get_external_booking_slots(
    service: str | None = Query(default=None, max_length=200),
    days: int = Query(default=3, ge=1, le=7),
    auth: tuple[Tenant, WebsiteConnection] = Depends(require_website_connection),
    db: AsyncSession = Depends(get_db),
) -> ExternalSlotsResponse:
    tenant, _conn = auth
    if not booking_on(tenant):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Booking is not enabled for this business.",
        )

    duration = resolve_service_duration(tenant, service)
    slots = await find_local_available_slots(
        db,
        tenant,
        days_ahead=days,
        slot_duration_minutes=duration,
        max_slots=12,
    )
    await db.commit()
    return ExternalSlotsResponse(
        timezone=tenant.timezone or "Asia/Kolkata",
        duration_minutes=duration,
        slots=[ExternalSlotItem(start_iso=s.start_iso, end_iso=s.end_iso) for s in slots],
    )


@router.post(
    "/appointments",
    response_model=ExternalAppointmentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_external_appointment(
    payload: ExternalAppointmentRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    auth: tuple[Tenant, WebsiteConnection] = Depends(require_website_connection),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ExternalAppointmentResponse:
    tenant, conn = auth
    ip = extract_client_ip(request, settings=settings)
    allowed, _retry = rate_limiter.check(
        f"ext_appt:{conn.id}:{ip}", limit=15, window_seconds=300
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many booking requests. Please wait a few minutes.",
        )

    if not booking_on(tenant):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointments are not enabled for this business.",
        )

    phone = normalize_phone(payload.customer_phone)
    if phone is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Enter a valid 10-digit mobile number.",
        )

    try:
        tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("Asia/Kolkata")

    try:
        start_time = _parse_iso(payload.start_iso)
        if start_time.tzinfo is None:
            start_time = start_time.replace(tzinfo=tz)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid start_iso timestamp.",
        ) from exc

    service_name = (payload.service_name or "").strip() or "Appointment"
    duration = resolve_service_duration(tenant, service_name)
    end_time = start_time + timedelta(minutes=duration)

    dup = await find_duplicate_appointment_for_phone(
        db, tenant.id, phone=phone, start_time=start_time, end_time=end_time
    )
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already have a booking at this time.",
        )

    busy = await db_busy_intervals(db, tenant, start_time, end_time)
    if not slot_has_room(
        start_time, end_time, busy, capacity=tenant_capacity(tenant)
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That slot was just taken. Please pick another time.",
        )

    lead = await _upsert_website_lead(
        db,
        tenant,
        customer_name=payload.customer_name,
        phone=phone,
        service_name=service_name,
    )

    target_status = (
        AppointmentStatus.PENDING_APPROVAL
        if getattr(tenant, "require_booking_approval", False)
        else AppointmentStatus.CONFIRMED
    )
    appt = Appointment(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        lead_id=lead.id,
        website_connection_id=conn.id,
        kind="booking",
        source="ai",
        customer_name=payload.customer_name.strip(),
        customer_phone=phone,
        service_name=service_name,
        start_time=start_time,
        end_time=end_time,
        status=target_status,
        notes=(payload.notes or "").strip() or f"Booked via {conn.site_name}",
    )
    db.add(appt)
    await db.commit()
    await db.refresh(appt)

    if email_configured(settings) and getattr(tenant, "owner_email", None):
        email_msg = build_booking_email(tenant=tenant, lead=lead, appointment=appt)
        background_tasks.add_task(send_owner_email, email_msg, settings=settings)

    _more, _queue_url, chat_url = _build_zeroleak_urls(settings, tenant, conn.origin)
    return ExternalAppointmentResponse(
        appointment_id=appt.id,
        status=appt.status.value,
        service_name=appt.service_name,
        start_time=appt.start_time,
        end_time=appt.end_time,
        more_info_url=chat_url,
    )


@router.post(
    "/tokens",
    response_model=ExternalTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_external_token(
    payload: ExternalTokenRequest,
    request: Request,
    auth: tuple[Tenant, WebsiteConnection] = Depends(require_website_connection),
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ExternalTokenResponse:
    tenant, conn = auth
    ip = extract_client_ip(request, settings=settings)
    allowed, _retry = rate_limiter.check(
        f"ext_token:{conn.id}:{ip}", limit=15, window_seconds=300
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many token requests. Please wait a few minutes.",
        )

    if not booking_on(tenant):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointments and live queue are not enabled for this business.",
        )
    if getattr(tenant, "queue_paused", False):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This business has paused new token requests right now.",
        )

    phone = normalize_phone(payload.customer_phone)
    if phone is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Enter a valid 10-digit mobile number.",
        )

    session = resolve_active_session(tenant, payload.session_key)
    existing_token = await find_active_token_for_phone(
        db,
        tenant.id,
        customer_phone=phone,
        queue_date=tenant_local_date(tenant),
        session_key=session["key"],
    )
    if existing_token is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This phone number already has an active token for this session.",
        )

    row = await request_token(
        db,
        tenant,
        customer_name=payload.customer_name.strip(),
        customer_phone=phone,
        session_key=session["key"],
        source="web",
        notes=(payload.notes or "").strip() or f"Booked via {conn.site_name}",
        duration_minutes=payload.duration_minutes,
    )
    row.website_connection_id = conn.id
    await db.commit()
    await db.refresh(row)

    web_base = settings.web_base_url.rstrip("/")
    slug = tenant.public_slug or str(tenant.id)
    more_info_url = (
        f"{web_base}/q/{quote(slug, safe='')}"
        f"?session={quote(row.session_key, safe='')}"
        f"&phone={quote(phone, safe='')}"
        f"&return_url={quote(conn.origin, safe='')}"
    )
    return ExternalTokenResponse(
        token_id=row.id,
        status=row.status,
        token_number=row.token_number,
        session_key=row.session_key,
        session_label=session["label"],
        queue_date=row.queue_date.isoformat(),
        more_info_url=more_info_url,
    )


# ---------------------------------------------------------------------------
# Validated return_url Check for Public ZeroLeak Pages
# ---------------------------------------------------------------------------


@public_return_router.get("/{slug}/validate-return", response_model=ValidateReturnResponse)
async def validate_return_url(
    slug: str,
    url: str = Query(..., min_length=4, max_length=1000),
    db: AsyncSession = Depends(get_db),
) -> ValidateReturnResponse:
    cleaned_slug = slug.strip().lower()
    tenant = (
        await db.execute(select(Tenant).where(Tenant.public_slug == cleaned_slug))
    ).scalar_one_or_none()
    if tenant is None:
        return ValidateReturnResponse(allowed=False)

    try:
        target_origin = normalize_origin(url)
    except HTTPException:
        return ValidateReturnResponse(allowed=False)

    conn = (
        await db.execute(
            select(WebsiteConnection)
            .where(
                WebsiteConnection.tenant_id == tenant.id,
                WebsiteConnection.origin == target_origin,
                WebsiteConnection.is_active.is_(True),
                WebsiteConnection.revoked_at.is_(None),
            )
            .order_by(WebsiteConnection.created_at.desc())
        )
    ).scalars().first()
    if conn is not None:
        return ValidateReturnResponse(
            allowed=True,
            url=conn.origin,
            site_name=conn.site_name,
        )

    if getattr(tenant, "website_url", None):
        try:
            if normalize_origin(tenant.website_url) == target_origin:
                return ValidateReturnResponse(
                    allowed=True,
                    url=target_origin,
                    site_name=tenant.business_name,
                )
        except HTTPException:
            pass

    return ValidateReturnResponse(allowed=False)
