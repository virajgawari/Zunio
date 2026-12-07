"""Google Calendar API v3 service for freebusy slot discovery and event creation."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.schemas import TimeSlot
from app.core.config import Settings, get_settings
from app.core.models import Appointment, AppointmentStatus, Lead, Tenant
from app.services.billing import tenant_has_feature
from app.services.whatsapp_v4 import normalize_phone_digits

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GCAL_API_BASE = "https://www.googleapis.com/calendar/v3"

WEEKDAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DEFAULT_WORKING_HOURS: dict[str, list[str]] = {
    "mon": ["10:00", "19:00"],
    "tue": ["10:00", "19:00"],
    "wed": ["10:00", "19:00"],
    "thu": ["10:00", "19:00"],
    "fri": ["10:00", "19:00"],
    "sat": ["10:00", "19:00"],
}


class CalendarNotConnectedError(RuntimeError):
    """Raised when a tenant has not connected Google Calendar OAuth tokens."""


class GoogleCalendarAPIError(RuntimeError):
    """Raised when Google Calendar API returns an error status."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(f"Google Calendar API HTTP {status_code}: {message}")
        self.status_code = status_code


SLOT_STEP_MINUTES = 30


@dataclass(slots=True)
class BusyInterval:
    """A busy period. ``full`` (blocked time, Google Calendar busy) closes the slot
    outright; a non-full interval is one booking that uses one unit of capacity."""

    start: datetime
    end: datetime
    full: bool = True


def peak_concurrency(
    intervals: list[tuple[datetime, datetime]], start: datetime, end: datetime
) -> int:
    """Most intervals that overlap one another at any instant inside [start, end)."""
    clipped = [(max(s, start), min(e, end)) for s, e in intervals if s < end and e > start]
    events: list[tuple[datetime, int]] = []
    for s, e in clipped:
        events.append((s, 1))
        events.append((e, -1))
    # Ends sort before starts at the same instant: back-to-back bookings don't overlap.
    events.sort(key=lambda ev: (ev[0], ev[1]))
    peak = current = 0
    for _, delta in events:
        current += delta
        peak = max(peak, current)
    return peak


def slot_has_room(
    start: datetime,
    end: datetime,
    busy_intervals: list[BusyInterval],
    capacity: int = 1,
) -> bool:
    """True when no full-busy interval overlaps and bookings leave a free unit."""
    bookings: list[tuple[datetime, datetime]] = []
    for b in busy_intervals:
        if not (b.start < end and b.end > start):
            continue
        if b.full:
            return False
        bookings.append((b.start, b.end))
    return peak_concurrency(bookings, start, end) < max(1, capacity)


@dataclass(slots=True)
class TokenRefreshResult:
    access_token: str
    expires_at: datetime


@dataclass(slots=True)
class CreatedCalendarEvent:
    event_id: str
    html_link: str | None = None


def _parse_hhmm(value: str) -> time:
    parts = value.strip().split(":")
    return time(hour=int(parts[0]), minute=int(parts[1]))


def _parse_iso(value: str) -> datetime:
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    return datetime.fromisoformat(normalized)


def compute_available_slots(
    *,
    busy_intervals: list[BusyInterval],
    working_hours: dict[str, Any] | None,
    timezone: str = "Asia/Kolkata",
    start_from: datetime | None = None,
    days_ahead: int = 3,
    slot_duration_minutes: int = 30,
    max_slots: int = 6,
    capacity: int = 1,
) -> list[TimeSlot]:
    """Compute open bookable slots within tenant working_hours.

    Slots start every ``SLOT_STEP_MINUTES`` and last ``slot_duration_minutes``. A slot is
    open when no full-busy interval overlaps it and fewer than ``capacity`` bookings run
    at the same time anywhere inside it.
    """
    tz = ZoneInfo(timezone)
    now = (start_from or datetime.now(tz)).astimezone(tz)
    hours_map = working_hours if working_hours else DEFAULT_WORKING_HOURS
    duration = timedelta(minutes=max(1, slot_duration_minutes))
    step = timedelta(minutes=SLOT_STEP_MINUTES)

    normalized_busy = [
        BusyInterval(start=b.start.astimezone(tz), end=b.end.astimezone(tz), full=b.full)
        for b in busy_intervals
        if b.end > b.start
    ]

    slots: list[TimeSlot] = []
    for day_offset in range(max(1, days_ahead)):
        day_date = (now + timedelta(days=day_offset)).date()
        weekday_key = WEEKDAY_KEYS[day_date.weekday()]
        day_window = hours_map.get(weekday_key)
        if not day_window or len(day_window) != 2:
            continue

        open_t = _parse_hhmm(str(day_window[0]))
        close_t = _parse_hhmm(str(day_window[1]))
        cursor = datetime.combine(day_date, open_t, tzinfo=tz)
        day_end = datetime.combine(day_date, close_t, tzinfo=tz)

        while cursor + duration <= day_end:
            slot_end = cursor + duration
            if cursor >= now:
                if slot_has_room(cursor, slot_end, normalized_busy, capacity):
                    slots.append(
                        TimeSlot(
                            start_iso=cursor.isoformat(),
                            end_iso=slot_end.isoformat(),
                        )
                    )
                    if len(slots) >= max_slots:
                        return slots
            cursor = cursor + step

    return slots


class GoogleCalendarService:
    """Async Google Calendar v3 client supporting freebusy queries and event creation."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._http_client = http_client

    async def _request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        form_data: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        if self._http_client is not None:
            resp = await self._http_client.request(
                method, url, headers=headers, json=json_body, data=form_data
            )
        else:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.request(
                    method, url, headers=headers, json=json_body, data=form_data
                )

        if resp.status_code >= 400:
            raise GoogleCalendarAPIError(resp.status_code, resp.text[:300])
        return resp.json()

    async def refresh_access_token(self, refresh_token: str) -> TokenRefreshResult:
        """Exchange a Google OAuth refresh token for a fresh access token."""
        body = await self._request(
            "POST",
            GOOGLE_TOKEN_URL,
            form_data={
                "client_id": self.settings.google_client_id,
                "client_secret": self.settings.google_client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        access_token = str(body["access_token"])
        expires_in = int(body.get("expires_in", 3600))
        expires_at = datetime.now(ZoneInfo("UTC")) + timedelta(seconds=expires_in)
        return TokenRefreshResult(access_token=access_token, expires_at=expires_at)

    async def get_freebusy(
        self,
        *,
        access_token: str,
        calendar_id: str,
        time_min: datetime,
        time_max: datetime,
        timezone: str = "Asia/Kolkata",
    ) -> list[BusyInterval]:
        """Query Google Calendar freeBusy endpoint and return busy intervals."""
        payload = {
            "timeMin": time_min.isoformat(),
            "timeMax": time_max.isoformat(),
            "timeZone": timezone,
            "items": [{"id": calendar_id}],
        }
        body = await self._request(
            "POST",
            f"{GCAL_API_BASE}/freeBusy",
            headers={"Authorization": f"Bearer {access_token}"},
            json_body=payload,
        )
        cal_data = (body.get("calendars") or {}).get(calendar_id) or {}
        raw_busy = cal_data.get("busy") or []
        return [
            BusyInterval(start=_parse_iso(item["start"]), end=_parse_iso(item["end"]))
            for item in raw_busy
            if "start" in item and "end" in item
        ]

    async def find_available_slots(
        self,
        tenant: Tenant,
        *,
        db: AsyncSession | None = None,
        start_from: datetime | None = None,
        days_ahead: int = 3,
        slot_duration_minutes: int = 30,
        max_slots: int = 6,
    ) -> list[TimeSlot]:
        """Fetch busy intervals from tenant's Google Calendar and return open slots.

        When ``db`` is given, confirmed DB rows (walk-ins, blocked time) are also busy.
        """
        if not tenant.gcal_access_token or not tenant_has_feature(tenant, "gcal_sync"):
            raise CalendarNotConnectedError(
                f"Tenant {tenant.id} has no Google Calendar access token."
            )

        tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
        window_start = (start_from or datetime.now(tz)).astimezone(tz)
        window_end = window_start + timedelta(days=max(1, days_ahead))
        calendar_id = tenant.gcal_calendar_id or "primary"

        busy = await self.get_freebusy(
            access_token=tenant.gcal_access_token,
            calendar_id=calendar_id,
            time_min=window_start,
            time_max=window_end,
            timezone=tenant.timezone or "Asia/Kolkata",
        )
        if db is not None:
            local = await db_busy_intervals(db, tenant, window_start, window_end)
            # Our own bookings are also written to Google Calendar. Drop a Google busy
            # period that exactly matches a local booking so it counts against capacity
            # once instead of closing the slot outright.
            booked = {(b.start, b.end) for b in local if not b.full}
            busy = [b for b in busy if (b.start, b.end) not in booked] + local
        return compute_available_slots(
            busy_intervals=busy,
            working_hours=tenant.working_hours,
            timezone=tenant.timezone or "Asia/Kolkata",
            start_from=window_start,
            days_ahead=days_ahead,
            slot_duration_minutes=slot_duration_minutes,
            max_slots=max_slots,
            capacity=tenant_capacity(tenant),
        )

    async def insert_event(
        self,
        *,
        access_token: str,
        calendar_id: str,
        summary: str,
        description: str,
        start_iso: str,
        end_iso: str,
        timezone: str = "Asia/Kolkata",
    ) -> CreatedCalendarEvent:
        """Create a Google Calendar event via events.insert."""
        encoded_cal_id = quote(calendar_id, safe="")
        payload = {
            "summary": summary,
            "description": description,
            "start": {"dateTime": start_iso, "timeZone": timezone},
            "end": {"dateTime": end_iso, "timeZone": timezone},
        }
        body = await self._request(
            "POST",
            f"{GCAL_API_BASE}/calendars/{encoded_cal_id}/events",
            headers={"Authorization": f"Bearer {access_token}"},
            json_body=payload,
        )
        return CreatedCalendarEvent(
            event_id=str(body["id"]),
            html_link=body.get("htmlLink"),
        )

    async def book_appointment(
        self,
        db: AsyncSession,
        *,
        tenant: Tenant,
        lead: Lead,
        slot: TimeSlot,
        service_name: str,
        quoted_price: float | None = None,
        currency: str = "INR",
        notes: str | None = None,
    ) -> Appointment:
        """Insert event into Google Calendar (if connected) and persist Appointment row."""
        if not tenant.gcal_access_token or not tenant_has_feature(tenant, "gcal_sync"):
            raise CalendarNotConnectedError(
                f"Tenant {tenant.id} has no Google Calendar access token."
            )

        customer_label = lead.customer_name or lead.customer_phone
        summary = f"{service_name} — {customer_label}"
        description_lines = [
            f"Customer: {customer_label}",
            f"WhatsApp: {lead.customer_phone}",
            f"Service: {service_name}",
        ]
        if quoted_price is not None:
            description_lines.append(f"Quoted Price: {currency} {quoted_price}")
        if notes:
            description_lines.append(f"Notes: {notes}")

        created = await self.insert_event(
            access_token=tenant.gcal_access_token,
            calendar_id=tenant.gcal_calendar_id or "primary",
            summary=summary,
            description="\n".join(description_lines),
            start_iso=slot.start_iso,
            end_iso=slot.end_iso,
            timezone=tenant.timezone or "Asia/Kolkata",
        )

        appointment = Appointment(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            lead_id=lead.id,
            gcal_event_id=created.event_id,
            service_name=service_name,
            quoted_price=Decimal(str(quoted_price)) if quoted_price is not None else None,
            currency=currency,
            start_time=_parse_iso(slot.start_iso),
            end_time=_parse_iso(slot.end_iso),
            status=AppointmentStatus.CONFIRMED,
            notes=notes,
        )
        db.add(appointment)
        await db.flush()
        return appointment


async def db_busy_intervals(
    db: AsyncSession,
    tenant: Tenant,
    window_start: datetime,
    window_end: datetime,
) -> list[BusyInterval]:
    """Busy intervals from confirmed & pending-approval DB rows: AI bookings, walk-ins and blocked time."""
    stmt = select(Appointment).where(
        Appointment.tenant_id == tenant.id,
        Appointment.status.in_(
            [AppointmentStatus.CONFIRMED, AppointmentStatus.PENDING_APPROVAL]
        ),
        Appointment.end_time > window_start,
        Appointment.start_time < window_end,
    )
    existing = list((await db.execute(stmt)).scalars().all())
    return [
        BusyInterval(
            start=a.start_time,
            end=a.end_time,
            full=(getattr(a, "kind", None) or "booking") == "block",
        )
        for a in existing
    ]


def tenant_capacity(tenant: Tenant) -> int:
    """Parallel bookings the tenant can serve (chairs / practitioners), clamped 1-50."""
    try:
        value = int(getattr(tenant, "capacity", 1) or 1)
    except (TypeError, ValueError):
        value = 1
    return min(50, max(1, value))


DEFAULT_SERVICE_DURATION_MINUTES = 30


def resolve_service_duration(tenant: Tenant, service_text: str | None) -> int:
    """Minutes for the requested service from the tenant's service_catalog.

    Keyword match in either direction (like intake rules); the longest matching keyword
    wins so "hair colour" beats "hair". Falls back to 30 minutes.
    """
    catalog = getattr(tenant, "service_catalog", None) or []
    text = (service_text or "").strip().lower()
    if not text or not isinstance(catalog, list):
        return DEFAULT_SERVICE_DURATION_MINUTES
    best: tuple[int, int] | None = None  # (keyword length, minutes)
    for item in catalog:
        if not isinstance(item, dict):
            continue
        kw = str(item.get("service_keyword") or "").strip().lower()
        try:
            minutes = int(item.get("duration_minutes") or 0)
        except (TypeError, ValueError):
            continue
        if not kw or minutes <= 0:
            continue
        if kw in text or text in kw:
            if best is None or len(kw) > best[0]:
                best = (len(kw), minutes)
    return best[1] if best else DEFAULT_SERVICE_DURATION_MINUTES


async def find_local_available_slots(
    db: AsyncSession,
    tenant: Tenant,
    *,
    start_from: datetime | None = None,
    days_ahead: int = 3,
    slot_duration_minutes: int = 30,
    max_slots: int = 6,
) -> list[TimeSlot]:
    """Compute open slots from tenant working_hours minus local confirmed appointments.

    Used when Google Calendar is on hold / not connected so booking flows stay functional.
    """
    tz = ZoneInfo(tenant.timezone or "Asia/Kolkata")
    window_start = (start_from or datetime.now(tz)).astimezone(tz)
    window_end = window_start + timedelta(days=max(1, days_ahead))

    busy = await db_busy_intervals(db, tenant, window_start, window_end)

    return compute_available_slots(
        busy_intervals=busy,
        working_hours=tenant.working_hours,
        timezone=tenant.timezone or "Asia/Kolkata",
        start_from=window_start,
        days_ahead=days_ahead,
        slot_duration_minutes=slot_duration_minutes,
        max_slots=max_slots,
        capacity=tenant_capacity(tenant),
    )


async def find_duplicate_appointment_for_phone(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    *,
    phone: str | None,
    start_time: datetime,
    end_time: datetime,
) -> Appointment | None:
    """Return an active overlapping appointment belonging to the same phone number."""
    target = normalize_phone_digits(phone or "")
    if len(target) < 7:
        return None
    stmt = (
        select(Appointment, Lead)
        .join(Lead, Appointment.lead_id == Lead.id)
        .where(
            Appointment.tenant_id == tenant_id,
            Appointment.status.in_(
                [AppointmentStatus.CONFIRMED, AppointmentStatus.PENDING_APPROVAL]
            ),
            Appointment.start_time < end_time,
            Appointment.end_time > start_time,
        )
    )
    rows = (await db.execute(stmt)).all()
    for row in rows:
        if not isinstance(row, tuple) or len(row) != 2:
            continue
        appt, lead_row = row
        for candidate_raw in (
            getattr(lead_row, "contact_phone", None),
            getattr(lead_row, "customer_phone", None),
        ):
            cand = normalize_phone_digits(candidate_raw or "")
            if len(cand) < 7:
                continue
            if cand == target or (
                len(cand) >= 10 and len(target) >= 10 and cand[-10:] == target[-10:]
            ):
                return appt
    return None


async def book_local_appointment(
    db: AsyncSession,
    *,
    tenant: Tenant,
    lead: Lead,
    slot: TimeSlot,
    service_name: str,
    quoted_price: float | None = None,
    currency: str = "INR",
    notes: str | None = None,
    status_override: AppointmentStatus | None = None,
) -> Appointment:
    """Persist an Appointment locally in PostgreSQL when Google Calendar is on hold."""
    target_status = status_override or (
        AppointmentStatus.PENDING_APPROVAL
        if getattr(tenant, "require_booking_approval", False)
        else AppointmentStatus.CONFIRMED
    )
    appointment = Appointment(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        lead_id=lead.id,
        gcal_event_id=None,
        service_name=service_name,
        quoted_price=Decimal(str(quoted_price)) if quoted_price is not None else None,
        currency=currency,
        start_time=_parse_iso(slot.start_iso),
        end_time=_parse_iso(slot.end_iso),
        status=target_status,
        notes=notes or "Booked via website chat (Google Calendar on hold)",
    )
    db.add(appointment)
    await db.flush()
    return appointment
