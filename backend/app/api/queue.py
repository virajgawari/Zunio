"""Receptionist Token Desk (/api/desk) and Public Live Queue Tracker (/api/public/{slug}/queue)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dashboard import _get_tenant_or_404
from app.core.auth import AuthClaims, require_tenant_member
from app.core.config import get_settings
from app.core.db import get_db
from app.core.models import QueueToken, QueueTokenStatus, Tenant
from app.core.phone import normalize_phone
from app.core.rate_limit import extract_client_ip, rate_limiter
from app.services.business_profile import booking_on
from app.services.queue import (
    QueueAlertItem,
    QueueSnapshot,
    _phones_match,
    advance_queue_next,
    approve_token,
    build_wa_me_url,
    build_whatsapp_chat_url,
    compute_queue_est_wait,
    create_walkin_token,
    estimate_wait_minutes,
    find_active_token_for_phone,
    format_appointment_notes,
    get_queue_snapshot,
    request_token,
    resolve_active_session,
    set_token_status,
    tenant_local_date,
)

desk_router = APIRouter(prefix="/api/desk", tags=["desk"])
public_queue_router = APIRouter(prefix="/api/public", tags=["public-queue"])


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class QueueSessionItem(BaseModel):
    key: str
    label: str
    start: str
    end: str
    max_tokens: int = 40


class QueueTokenItem(BaseModel):
    id: uuid.UUID
    queue_date: date
    session_key: str
    token_number: int | None = None
    status: str
    source: str
    customer_name: str
    customer_phone: str
    notes: str | None = None
    duration_minutes: int | None = None
    created_at: datetime


class QueueAlertOut(BaseModel):
    token_id: uuid.UUID
    token_number: int
    customer_name: str
    customer_phone: str
    alert_type: str
    people_ahead: int
    message_text: str
    wa_me_url: str
    sent_via_cloud_api: bool


class QueueSnapshotResponse(BaseModel):
    tenant_id: uuid.UUID
    business_name: str
    public_slug: str | None = None
    booking_mode: str
    queue_date: date
    session_key: str
    session_label: str
    sessions: list[QueueSessionItem]
    avg_token_minutes: int
    queue_paused: bool
    whatsapp_connected: bool
    now_serving: QueueTokenItem | None = None
    waiting: list[QueueTokenItem]
    pending: list[QueueTokenItem]
    served_count: int
    skipped_count: int


class QueueApproveResponse(BaseModel):
    token: QueueTokenItem
    alert: QueueAlertOut


class QueueWalkinRequest(BaseModel):
    customer_name: str = Field(..., min_length=1, max_length=120)
    customer_phone: str = Field(..., min_length=6, max_length=32)
    session_key: str | None = Field(default=None, max_length=40)
    queue_date: date | None = None
    notes: str | None = Field(default=None, max_length=500)
    duration_minutes: int | None = Field(default=None, ge=5, le=240)


class QueueWalkinResponse(BaseModel):
    token: QueueTokenItem
    wa_me_url: str


class QueueNextRequest(BaseModel):
    queue_date: date | None = None
    session_key: str | None = None


class QueueNextResponse(BaseModel):
    snapshot: QueueSnapshotResponse
    alerts: list[QueueAlertOut]


class QueueConfigPatchRequest(BaseModel):
    booking_mode: Literal["time_slots", "token_queue"] | None = None
    require_booking_approval: bool | None = None
    avg_token_minutes: int | None = Field(default=None, ge=1, le=120)
    queue_paused: bool | None = None
    queue_sessions: list[QueueSessionItem] | None = None


class PublicMyTokenOut(BaseModel):
    id: uuid.UUID
    status: str
    token_number: int | None = None
    session_key: str
    people_ahead: int | None = None
    est_wait_minutes: int | None = None
    customer_name: str | None = None
    notes: str | None = None
    duration_minutes: int | None = None
    source: str | None = None


class PublicQueueResponse(BaseModel):
    business_name: str
    public_slug: str
    booking_mode: str
    queue_date: date
    session_key: str
    session_label: str
    sessions: list[QueueSessionItem]
    now_serving_number: int | None = None
    waiting_count: int
    est_wait_minutes: int
    avg_token_minutes: int
    queue_paused: bool
    whatsapp_chat_url: str | None = None
    my_token: PublicMyTokenOut | None = None


class PublicTokenRequestIn(BaseModel):
    customer_name: str = Field(..., min_length=1, max_length=120)
    customer_phone: str = Field(..., min_length=6, max_length=32)
    session_key: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=500)
    duration_minutes: int | None = Field(default=None, ge=5, le=240)


class PublicTokenRequestOut(BaseModel):
    token_id: uuid.UUID
    status: str
    session_key: str
    session_label: str
    queue_date: date
    clinic_wa_me_url: str | None = None


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------


def _serialize_token(row: QueueToken) -> QueueTokenItem:
    return QueueTokenItem(
        id=row.id,
        queue_date=row.queue_date,
        session_key=row.session_key,
        token_number=row.token_number,
        status=row.status,
        source=row.source,
        customer_name=row.customer_name,
        customer_phone=row.customer_phone,
        notes=row.notes,
        duration_minutes=getattr(row, "duration_minutes", None),
        created_at=row.created_at,
    )


def _serialize_alert(a: QueueAlertItem) -> QueueAlertOut:
    return QueueAlertOut(
        token_id=a.token_id,
        token_number=a.token_number,
        customer_name=a.customer_name,
        customer_phone=a.customer_phone,
        alert_type=a.alert_type,
        people_ahead=a.people_ahead,
        message_text=a.message_text,
        wa_me_url=a.wa_me_url,
        sent_via_cloud_api=a.sent_via_cloud_api,
    )


def _serialize_snapshot(tenant: Tenant, snap: QueueSnapshot) -> QueueSnapshotResponse:
    return QueueSnapshotResponse(
        tenant_id=tenant.id,
        business_name=tenant.business_name,
        public_slug=tenant.public_slug,
        booking_mode=getattr(tenant, "booking_mode", "time_slots") or "time_slots",
        queue_date=snap.queue_date,
        session_key=snap.session_key,
        session_label=snap.session_label,
        sessions=[QueueSessionItem(**s) for s in snap.sessions],
        avg_token_minutes=snap.avg_token_minutes,
        queue_paused=snap.queue_paused,
        whatsapp_connected=bool(
            (getattr(tenant, "whatsapp_phone_id", None) or "").strip()
            and (getattr(tenant, "whatsapp_access_token", None) or "").strip()
        ),
        now_serving=_serialize_token(snap.now_serving) if snap.now_serving else None,
        waiting=[_serialize_token(r) for r in snap.waiting],
        pending=[_serialize_token(r) for r in snap.pending],
        served_count=snap.served_count,
        skipped_count=snap.skipped_count,
    )


async def _get_tenant_by_slug_or_404(db: AsyncSession, slug: str) -> Tenant:
    stmt = select(Tenant).where(Tenant.public_slug == slug.strip())
    tenant = (await db.execute(stmt)).scalar_one_or_none()
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Business not found.")
    return tenant


# ---------------------------------------------------------------------------
# Receptionist Desk Endpoints (/api/desk/{tenant_id}/...)
# ---------------------------------------------------------------------------


@desk_router.get("/{tenant_id}/queue", response_model=QueueSnapshotResponse)
async def get_desk_queue(
    tenant_id: uuid.UUID,
    queue_date: date | None = Query(default=None),
    session_key: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_member),
) -> QueueSnapshotResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    snap = await get_queue_snapshot(db, tenant, queue_date=queue_date, session_key=session_key)
    return _serialize_snapshot(tenant, snap)


@desk_router.patch("/{tenant_id}/config", response_model=QueueSnapshotResponse)
async def update_desk_config(
    tenant_id: uuid.UUID,
    payload: QueueConfigPatchRequest,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_member),
) -> QueueSnapshotResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    if payload.booking_mode is not None:
        tenant.booking_mode = payload.booking_mode
    if payload.require_booking_approval is not None:
        tenant.require_booking_approval = payload.require_booking_approval
    if payload.avg_token_minutes is not None:
        tenant.avg_token_minutes = payload.avg_token_minutes
    if payload.queue_paused is not None:
        tenant.queue_paused = payload.queue_paused
    if payload.queue_sessions is not None:
        tenant.queue_sessions = [s.model_dump() for s in payload.queue_sessions]
    await db.flush()
    await db.commit()
    snap = await get_queue_snapshot(db, tenant)
    return _serialize_snapshot(tenant, snap)


@desk_router.post("/{tenant_id}/tokens/{token_id}/approve", response_model=QueueApproveResponse)
async def approve_desk_token(
    tenant_id: uuid.UUID,
    token_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_member),
) -> QueueApproveResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    settings = get_settings()
    try:
        row, alert = await approve_token(
            db, tenant, token_id, web_base_url=settings.web_base_url
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await db.commit()
    return QueueApproveResponse(token=_serialize_token(row), alert=_serialize_alert(alert))


@desk_router.post("/{tenant_id}/tokens/{token_id}/reject", response_model=QueueTokenItem)
async def reject_desk_token(
    tenant_id: uuid.UUID,
    token_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_member),
) -> QueueTokenItem:
    tenant = await _get_tenant_or_404(db, tenant_id)
    try:
        row = await set_token_status(db, tenant, token_id, QueueTokenStatus.CANCELLED)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await db.commit()
    return _serialize_token(row)


@desk_router.post("/{tenant_id}/tokens/{token_id}/skip", response_model=QueueTokenItem)
async def skip_desk_token(
    tenant_id: uuid.UUID,
    token_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_member),
) -> QueueTokenItem:
    tenant = await _get_tenant_or_404(db, tenant_id)
    try:
        row = await set_token_status(db, tenant, token_id, QueueTokenStatus.SKIPPED)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await db.commit()
    return _serialize_token(row)


@desk_router.post(
    "/{tenant_id}/tokens/walkin",
    response_model=QueueWalkinResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_desk_walkin(
    tenant_id: uuid.UUID,
    payload: QueueWalkinRequest,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_member),
) -> QueueWalkinResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    phone = normalize_phone(payload.customer_phone)
    if phone is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Enter a valid mobile number.",
        )
    settings = get_settings()
    row, wa_url = await create_walkin_token(
        db,
        tenant,
        customer_name=payload.customer_name,
        customer_phone=phone,
        session_key=payload.session_key,
        notes=payload.notes,
        queue_date=payload.queue_date,
        web_base_url=settings.web_base_url,
        duration_minutes=payload.duration_minutes,
    )
    await db.commit()
    return QueueWalkinResponse(token=_serialize_token(row), wa_me_url=wa_url)


@desk_router.post("/{tenant_id}/queue/next", response_model=QueueNextResponse)
async def advance_desk_queue(
    tenant_id: uuid.UUID,
    payload: QueueNextRequest | None = None,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_member),
) -> QueueNextResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    settings = get_settings()
    snap, alerts = await advance_queue_next(
        db,
        tenant,
        queue_date=payload.queue_date if payload else None,
        session_key=payload.session_key if payload else None,
        web_base_url=settings.web_base_url,
    )
    await db.commit()
    return QueueNextResponse(
        snapshot=_serialize_snapshot(tenant, snap),
        alerts=[_serialize_alert(a) for a in alerts],
    )


# ---------------------------------------------------------------------------
# Public Live Queue Tracker Endpoints (/api/public/{slug}/queue)
# ---------------------------------------------------------------------------


@public_queue_router.get("/{slug}/queue", response_model=PublicQueueResponse)
async def get_public_queue(
    slug: str,
    session_key: str | None = Query(default=None),
    phone: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> PublicQueueResponse:
    tenant = await _get_tenant_by_slug_or_404(db, slug)
    if not booking_on(tenant):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointments and live queue are not enabled for this business.",
        )
    snap = await get_queue_snapshot(db, tenant, session_key=session_key)

    my_token_out: PublicMyTokenOut | None = None
    raw_phone = (phone or "").strip()
    if raw_phone:
        q_date = tenant_local_date(tenant)
        stmt = (
            select(QueueToken)
            .where(
                QueueToken.tenant_id == tenant.id,
                QueueToken.queue_date == q_date,
                QueueToken.session_key == snap.session_key,
                QueueToken.status != QueueTokenStatus.CANCELLED.value,
            )
            .order_by(QueueToken.created_at.desc())
        )
        candidates = list((await db.execute(stmt)).scalars().all())
        mine = next((row for row in candidates if _phones_match(row.customer_phone, raw_phone)), None)
        if mine is not None:
            ahead: int | None = None
            est: int | None = None
            if mine.status == QueueTokenStatus.CALLED.value:
                ahead = 0
                est = 0
            elif mine.status == QueueTokenStatus.WAITING.value and mine.token_number is not None:
                ahead_tokens = (
                    [snap.now_serving] if snap.now_serving is not None else []
                ) + [
                    w
                    for w in snap.waiting
                    if w.token_number is not None and w.token_number < mine.token_number
                ]
                ahead = len(ahead_tokens)
                est = estimate_wait_minutes(ahead_tokens, snap.avg_token_minutes)
            tz_name = getattr(tenant, "timezone", None) or "Asia/Kolkata"
            my_token_out = PublicMyTokenOut(
                id=mine.id,
                status=mine.status,
                token_number=mine.token_number,
                session_key=mine.session_key,
                people_ahead=ahead,
                est_wait_minutes=est,
                customer_name=mine.customer_name,
                notes=format_appointment_notes(mine.notes, tz_name),
                duration_minutes=getattr(mine, "duration_minutes", None),
                source=mine.source,
            )

    return PublicQueueResponse(
        business_name=tenant.business_name,
        public_slug=tenant.public_slug or slug,
        booking_mode=getattr(tenant, "booking_mode", "time_slots") or "time_slots",
        queue_date=snap.queue_date,
        session_key=snap.session_key,
        session_label=snap.session_label,
        sessions=[QueueSessionItem(**s) for s in snap.sessions],
        now_serving_number=snap.now_serving.token_number if snap.now_serving else None,
        waiting_count=len(snap.waiting),
        est_wait_minutes=compute_queue_est_wait(snap),
        avg_token_minutes=snap.avg_token_minutes,
        queue_paused=snap.queue_paused,
        whatsapp_chat_url=build_whatsapp_chat_url(tenant),
        my_token=my_token_out,
    )


@public_queue_router.post(
    "/{slug}/queue/request",
    response_model=PublicTokenRequestOut,
    status_code=status.HTTP_201_CREATED,
)
async def request_public_token(
    slug: str,
    payload: PublicTokenRequestIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> PublicTokenRequestOut:
    settings = get_settings()
    ip = extract_client_ip(request, settings=settings)
    allowed, _retry = rate_limiter.check(
        f"public_queue_req:{slug}:{ip}", limit=15, window_seconds=300
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many token requests. Please wait a few minutes.",
        )

    tenant = await _get_tenant_by_slug_or_404(db, slug)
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
        customer_name=payload.customer_name,
        customer_phone=phone,
        session_key=session["key"],
        source="web",
        notes=payload.notes,
        duration_minutes=payload.duration_minutes,
    )
    await db.commit()

    clinic_phone = (
        getattr(tenant, "whatsapp_display_phone", None)
        or getattr(tenant, "owner_whatsapp_phone", None)
        or ""
    ).strip()
    clinic_wa_url: str | None = None
    if clinic_phone:
        msg = (
            f"Hi {tenant.business_name}, I requested a token for {session['label']}. "
            f"Name: {row.customer_name}, Phone: {row.customer_phone}."
        )
        clinic_wa_url = build_wa_me_url(clinic_phone, msg)

    return PublicTokenRequestOut(
        token_id=row.id,
        status=row.status,
        session_key=row.session_key,
        session_label=session["label"],
        queue_date=row.queue_date,
        clinic_wa_me_url=clinic_wa_url,
    )
