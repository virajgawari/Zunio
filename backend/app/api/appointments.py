"""Owner appointments view: list, manual/walk-in bookings, blocked time, cancel, reschedule (Task 7.3).

Walk-ins and blocks are stored as CONFIRMED ``appointments`` rows without a lead, so the AI
slot finder (``app.services.gcal.db_busy_intervals``) excludes them. Cancelling frees the slot.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dashboard import _get_tenant_or_404
from app.core.auth import AuthClaims, require_tenant_owner
from app.core.config import get_settings
from app.core.db import get_db
from app.core.models import (
    Appointment,
    AppointmentStatus,
    Lead,
    Message,
    MessageDirection,
    QueueToken,
    QueueTokenStatus,
    Tenant,
)
from app.core.phone import effective_contact_phone, normalize_phone
from app.services.queue import approve_token
from app.services.gcal import (
    BusyInterval,
    DEFAULT_WORKING_HOURS,
    WEEKDAY_KEYS,
    find_local_available_slots,
    slot_has_room,
    tenant_capacity,
)

router = APIRouter(prefix="/api/dashboard", tags=["appointments"])

MAX_DURATION = timedelta(hours=12)
OVERLAP_DETAIL = "That time overlaps another appointment or blocked time."


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class OwnerAppointmentItem(BaseModel):
    id: uuid.UUID
    kind: str
    source: str
    status: AppointmentStatus
    service_name: str
    start_time: datetime
    end_time: datetime
    customer_name: str | None = None
    customer_phone: str | None = None
    lead_id: uuid.UUID | None = None
    notes: str | None = None
    quoted_price: float | None = None
    currency: str = "INR"


class AppointmentListResponse(BaseModel):
    timezone: str
    items: list[OwnerAppointmentItem]


class DaySlotItem(BaseModel):
    start_iso: str
    end_iso: str


class DayCalendarResponse(BaseModel):
    timezone: str
    date: date
    working_window: list[str] | None = None
    capacity: int = 1
    appointments: list[OwnerAppointmentItem]
    open_slots: list[DaySlotItem]


class AppointmentCreateRequest(BaseModel):
    kind: Literal["booking", "block"] = "booking"
    start_iso: str
    end_iso: str | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=720)
    service_name: str | None = Field(default=None, max_length=200)
    customer_name: str | None = Field(default=None, max_length=120)
    customer_phone: str | None = Field(default=None, max_length=32)
    notes: str | None = Field(default=None, max_length=1000)


class AppointmentRescheduleRequest(BaseModel):
    start_iso: str
    end_iso: str | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=720)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _tenant_tz(tenant: Tenant) -> ZoneInfo:
    try:
        return ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        return ZoneInfo("Asia/Kolkata")


def _parse_dt(value: str, tz: ZoneInfo, field: str) -> datetime:
    """Parse an ISO time; a time without an offset is read in the tenant's timezone."""
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{field} is not a valid ISO date-time.",
        ) from exc
    return dt.replace(tzinfo=tz) if dt.tzinfo is None else dt


def _resolve_window(
    tz: ZoneInfo, start_iso: str, end_iso: str | None, duration_minutes: int | None
) -> tuple[datetime, datetime]:
    start = _parse_dt(start_iso, tz, "start_iso")
    if end_iso:
        end = _parse_dt(end_iso, tz, "end_iso")
    elif duration_minutes:
        end = start + timedelta(minutes=duration_minutes)
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Give either end_iso or duration_minutes.",
        )
    if end <= start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="End time must be after start time.",
        )
    if end - start > MAX_DURATION:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="An appointment or block can last at most 12 hours.",
        )
    return start, end


async def _rows_in_window(
    db: AsyncSession, tenant_id: uuid.UUID, start: datetime, end: datetime
) -> list[Appointment]:
    stmt = (
        select(Appointment)
        .where(
            Appointment.tenant_id == tenant_id,
            Appointment.end_time > start,
            Appointment.start_time < end,
        )
        .order_by(Appointment.start_time)
    )
    return list((await db.execute(stmt)).scalars().all())


async def _assert_no_overlap(
    db: AsyncSession,
    tenant: Tenant,
    start: datetime,
    end: datetime,
    *,
    kind: str = "booking",
    exclude_id: uuid.UUID | None = None,
) -> None:
    """409 unless the window fits.

    Blocked time is exclusive: it may not overlap anything, and nothing may overlap it.
    Bookings may run in parallel up to the tenant's capacity (chairs / practitioners).
    """
    busy: list[BusyInterval] = []
    for row in await _rows_in_window(db, tenant.id, start, end):
        if row.id == exclude_id or row.status not in (
            AppointmentStatus.CONFIRMED,
            AppointmentStatus.PENDING_APPROVAL,
        ):
            continue
        if row.start_time < end and row.end_time > start:
            if kind == "block":
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=OVERLAP_DETAIL)
            busy.append(
                BusyInterval(
                    start=row.start_time,
                    end=row.end_time,
                    full=(row.kind or "booking") == "block",
                )
            )
    if not slot_has_room(start, end, busy, tenant_capacity(tenant)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=OVERLAP_DETAIL)


async def _get_appointment_or_404(
    db: AsyncSession, tenant_id: uuid.UUID, appointment_id: uuid.UUID
) -> Appointment:
    stmt = select(Appointment).where(
        Appointment.id == appointment_id,
        Appointment.tenant_id == tenant_id,
    )
    row = (await db.execute(stmt)).scalar_one_or_none()
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")
    return row


def _serialize(row: Appointment, lead: Lead | None = None) -> OwnerAppointmentItem:
    name = row.customer_name or (lead.customer_name if lead else None)
    phone = row.customer_phone or (effective_contact_phone(lead) if lead else None)
    return OwnerAppointmentItem(
        id=row.id,
        kind=row.kind or "booking",
        source=row.source or "ai",
        status=row.status,
        service_name=row.service_name,
        start_time=row.start_time,
        end_time=row.end_time,
        customer_name=name,
        customer_phone=phone,
        lead_id=row.lead_id,
        notes=row.notes,
        quoted_price=float(row.quoted_price) if row.quoted_price is not None else None,
        currency=row.currency or "INR",
    )


async def _leads_by_id(
    db: AsyncSession, tenant_id: uuid.UUID, rows: list[Appointment]
) -> dict[uuid.UUID, Lead]:
    lead_ids = list({r.lead_id for r in rows if r.lead_id is not None})
    if not lead_ids:
        return {}
    stmt = select(Lead).where(Lead.tenant_id == tenant_id, Lead.id.in_(lead_ids))
    return {lead.id: lead for lead in (await db.execute(stmt)).scalars().all()}


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/{tenant_id}/appointments", response_model=AppointmentListResponse)
async def list_appointments(
    tenant_id: uuid.UUID,
    start: str | None = Query(default=None, description="ISO start; default today 00:00"),
    days: int = Query(default=14, ge=1, le=60),
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> AppointmentListResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    tz = _tenant_tz(tenant)
    if start:
        window_start = _parse_dt(start, tz, "start")
    else:
        window_start = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    window_end = window_start + timedelta(days=days)

    rows = await _rows_in_window(db, tenant_id, window_start, window_end)
    rows = [r for r in rows if r.status != AppointmentStatus.RESCHEDULED]
    rows.sort(key=lambda r: r.start_time)
    leads = await _leads_by_id(db, tenant_id, rows)
    return AppointmentListResponse(
        timezone=str(tz.key),
        items=[_serialize(r, leads.get(r.lead_id) if r.lead_id else None) for r in rows],
    )


@router.post(
    "/{tenant_id}/appointments",
    response_model=OwnerAppointmentItem,
    status_code=status.HTTP_201_CREATED,
)
async def create_appointment(
    tenant_id: uuid.UUID,
    payload: AppointmentCreateRequest,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> OwnerAppointmentItem:
    tenant = await _get_tenant_or_404(db, tenant_id)
    tz = _tenant_tz(tenant)
    start, end = _resolve_window(tz, payload.start_iso, payload.end_iso, payload.duration_minutes)

    customer_name: str | None = None
    customer_phone: str | None = None
    if payload.kind == "booking":
        customer_name = (payload.customer_name or "").strip() or None
        if not customer_name:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Customer name is required for a booking.",
            )
        customer_phone = normalize_phone(payload.customer_phone)
        if customer_phone is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Enter a valid mobile number.",
            )
        service_name = (payload.service_name or "").strip() or "Walk-in"
    else:
        service_name = (payload.service_name or "").strip() or "Blocked"

    await _assert_no_overlap(db, tenant, start, end, kind=payload.kind)

    row = Appointment(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        lead_id=None,
        gcal_event_id=None,
        kind=payload.kind,
        source="manual",
        customer_name=customer_name,
        customer_phone=customer_phone,
        service_name=service_name,
        quoted_price=None,
        currency="INR",
        start_time=start,
        end_time=end,
        status=AppointmentStatus.CONFIRMED,
        notes=(payload.notes or "").strip() or None,
    )
    db.add(row)
    await db.flush()
    await db.commit()
    return _serialize(row)


@router.post("/{tenant_id}/appointments/{appointment_id}/cancel", response_model=OwnerAppointmentItem)
async def cancel_appointment(
    tenant_id: uuid.UUID,
    appointment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> OwnerAppointmentItem:
    await _get_tenant_or_404(db, tenant_id)
    row = await _get_appointment_or_404(db, tenant_id, appointment_id)
    if row.status != AppointmentStatus.CANCELLED:
        row.status = AppointmentStatus.CANCELLED
        await db.flush()
        await db.commit()
    leads = await _leads_by_id(db, tenant_id, [row])
    return _serialize(row, leads.get(row.lead_id) if row.lead_id else None)


@router.patch("/{tenant_id}/appointments/{appointment_id}", response_model=OwnerAppointmentItem)
async def reschedule_appointment(
    tenant_id: uuid.UUID,
    appointment_id: uuid.UUID,
    payload: AppointmentRescheduleRequest,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> OwnerAppointmentItem:
    tenant = await _get_tenant_or_404(db, tenant_id)
    row = await _get_appointment_or_404(db, tenant_id, appointment_id)
    if row.status != AppointmentStatus.CONFIRMED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only a confirmed appointment can be rescheduled.",
        )
    tz = _tenant_tz(tenant)
    duration_minutes = payload.duration_minutes
    if not payload.end_iso and not duration_minutes:
        # Keep the current length when only a new start is given.
        duration_minutes = int((row.end_time - row.start_time).total_seconds() // 60)
    start, end = _resolve_window(tz, payload.start_iso, payload.end_iso, duration_minutes)
    await _assert_no_overlap(
        db, tenant, start, end, kind=row.kind or "booking", exclude_id=row.id
    )

    row.start_time = start
    row.end_time = end
    await db.flush()
    await db.commit()
    leads = await _leads_by_id(db, tenant_id, [row])
    return _serialize(row, leads.get(row.lead_id) if row.lead_id else None)


@router.get("/{tenant_id}/appointments/day", response_model=DayCalendarResponse)
async def get_day_calendar(
    tenant_id: uuid.UUID,
    target_date: date | None = Query(default=None, alias="date"),
    duration_minutes: int = Query(default=30, ge=5, le=240),
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> DayCalendarResponse:
    """Return one day's booked/pending/blocked appointments plus open AI-bookable slots."""
    tenant = await _get_tenant_or_404(db, tenant_id)
    tz = _tenant_tz(tenant)
    now_local = datetime.now(tz)
    day = target_date or now_local.date()
    day_start = datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=tz)
    day_end = day_start + timedelta(days=1)

    hours_map = tenant.working_hours if tenant.working_hours else DEFAULT_WORKING_HOURS
    weekday_key = WEEKDAY_KEYS[day.weekday()]
    raw_window = hours_map.get(weekday_key)
    working_window = (
        [str(raw_window[0]), str(raw_window[1])]
        if isinstance(raw_window, list) and len(raw_window) == 2
        else None
    )

    rows = await _rows_in_window(db, tenant_id, day_start, day_end)
    rows = [r for r in rows if r.status != AppointmentStatus.RESCHEDULED]
    rows.sort(key=lambda r: r.start_time)
    leads = await _leads_by_id(db, tenant_id, rows)

    slot_start_from = max(day_start, now_local) if day == now_local.date() else day_start
    slots = await find_local_available_slots(
        db,
        tenant,
        start_from=slot_start_from,
        days_ahead=1,
        slot_duration_minutes=duration_minutes,
        max_slots=48,
    )
    day_prefix = day.isoformat()
    open_slots = [
        DaySlotItem(start_iso=s.start_iso, end_iso=s.end_iso)
        for s in slots
        if s.start_iso.startswith(day_prefix)
    ]

    return DayCalendarResponse(
        timezone=str(tz.key),
        date=day,
        working_window=working_window,
        capacity=tenant_capacity(tenant),
        appointments=[_serialize(r, leads.get(r.lead_id) if r.lead_id else None) for r in rows],
        open_slots=open_slots,
    )


@router.post("/{tenant_id}/appointments/{appointment_id}/approve", response_model=OwnerAppointmentItem)
async def approve_appointment(
    tenant_id: uuid.UUID,
    appointment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> OwnerAppointmentItem:
    tenant = await _get_tenant_or_404(db, tenant_id)
    row = await _get_appointment_or_404(db, tenant_id, appointment_id)
    if row.status == AppointmentStatus.PENDING_APPROVAL:
        row.status = AppointmentStatus.CONFIRMED
        if row.lead_id is not None:
            tok_stmt = (
                select(QueueToken)
                .where(
                    QueueToken.tenant_id == tenant.id,
                    QueueToken.lead_id == row.lead_id,
                    QueueToken.status == QueueTokenStatus.PENDING_APPROVAL.value,
                )
                .order_by(QueueToken.created_at.desc())
                .limit(1)
            )
            pending_tok = (await db.execute(tok_stmt)).scalar_one_or_none()
            if pending_tok is not None:
                settings = get_settings()
                await approve_token(
                    db, tenant, pending_tok.id, web_base_url=settings.web_base_url
                )
            else:
                tz = _tenant_tz(tenant.timezone)
                when_str = row.start_time.astimezone(tz).strftime("%a %d %b, %I:%M %p")
                db.add(
                    Message(
                        id=uuid.uuid4(),
                        tenant_id=tenant.id,
                        lead_id=row.lead_id,
                        direction=MessageDirection.OUTBOUND,
                        content=(
                            f"Your {row.service_name} appointment at {tenant.business_name} "
                            f"for {when_str} is confirmed!"
                        ),
                        agent_name="owner",
                        critic_verdict="approved",
                    )
                )
        await db.flush()
        await db.commit()
    elif row.status != AppointmentStatus.CONFIRMED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot approve an appointment in status {row.status.value}.",
        )
    leads = await _leads_by_id(db, tenant_id, [row])
    return _serialize(row, leads.get(row.lead_id) if row.lead_id else None)
