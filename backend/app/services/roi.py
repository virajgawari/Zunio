"""ROI statistics shared by the dashboard and the owner digest / weekly report."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, time
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.models import (
    Appointment,
    AppointmentStatus,
    Lead,
    LeadState,
    Message,
    MessageDirection,
    Tenant,
)
from app.services.gcal import DEFAULT_WORKING_HOURS, WEEKDAY_KEYS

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


@dataclass(slots=True)
class RoiStats:
    confirmed_appointments: int = 0
    confirmed_bookings_value: float = 0.0
    after_hours_bookings_count: int = 0
    after_hours_bookings_value: float = 0.0
    bookings_currency: str = "INR"
    price_guardrails_triggered: int = 0
    verified_replies_count: int = 0
    reminders_sent: int = 0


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


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _in_window(dt: datetime | None, since: datetime | None, until: datetime | None) -> bool:
    if since is None and until is None:
        return True
    moment = _aware(dt)
    if moment is None:
        return False
    if since is not None and moment < since:
        return False
    if until is not None and moment >= until:
        return False
    return True


async def compute_roi_stats(
    db: AsyncSession,
    tenant: Tenant,
    since: datetime | None = None,
    until: datetime | None = None,
    *,
    leads: list[Lead] | None = None,
    messages: list[Message] | None = None,
) -> RoiStats:
    """ROI numbers for ``tenant``; ``since``/``until`` (aware, [since, until)) bound the window."""
    tenant_id: uuid.UUID = tenant.id
    if leads is None:
        leads = list((await db.execute(select(Lead).where(Lead.tenant_id == tenant_id))).scalars().all())
    if messages is None:
        messages = list(
            (await db.execute(select(Message).where(Message.tenant_id == tenant_id))).scalars().all()
        )

    appt_rows_res = await db.execute(
        select(Appointment).where(
            Appointment.tenant_id == tenant_id,
            Appointment.status == AppointmentStatus.CONFIRMED,
        )
    )
    all_confirmed = [
        a
        for a in appt_rows_res.scalars().all()
        if _in_window(getattr(a, "created_at", None), since, until)
    ]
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

    stats = RoiStats(confirmed_appointments=len(confirmed_appts), reminders_sent=reminders_sent)
    total_value = 0.0
    after_hours_value = 0.0
    for appt in confirmed_appts:
        if appt.currency:
            stats.bookings_currency = appt.currency
        price = float(appt.quoted_price) if appt.quoted_price is not None else 0.0
        total_value += price
        if _is_after_hours(appt.created_at, tenant.working_hours, tenant.timezone):
            stats.after_hours_bookings_count += 1
            after_hours_value += price
    stats.confirmed_bookings_value = round(total_value, 2)
    stats.after_hours_bookings_value = round(after_hours_value, 2)

    windowed = [m for m in messages if _in_window(m.created_at, since, until)]
    critic_rejected_lead_ids = {m.lead_id for m in windowed if m.critic_verdict == "rejected"}
    critic_rejected_count = sum(1 for m in windowed if m.critic_verdict == "rejected")
    discount_escalated_leads = sum(
        1
        for lead in leads
        if lead.state == LeadState.ESCALATED
        and lead.id not in critic_rejected_lead_ids
        and _in_window(getattr(lead, "created_at", None), since, until)
        and _is_price_or_discount_guardrail(lead.escalation_reason)
    )
    stats.price_guardrails_triggered = critic_rejected_count + discount_escalated_leads
    stats.verified_replies_count = sum(
        1
        for m in windowed
        if m.direction != MessageDirection.INBOUND
        and m.critic_verdict == "approved"
        and bool(m.cited_chunk_ids)
    )
    return stats
