"""Appointment reminders (Task 7.6).

Two reminders per confirmed booking:
  * day-before — when the start is 20–28h away
  * 2h         — when the start is 1.5–2.5h away

Nothing is sent during quiet hours (21:00–08:00 tenant-local). A deferred reminder
goes out on the first run after quiet hours while its window is still open; a 2h
reminder whose window has passed is simply skipped (never sent after the start).

Channel: WhatsApp text to the customer when the tenant has WhatsApp connected;
otherwise one email per tenant per run to the owner listing whom to remind.
Each reminder's ``*_sent_at`` column is stamped so it never goes out twice.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.models import Appointment, AppointmentStatus, Lead, PlanStatus, Tenant
from app.core.phone import effective_contact_phone
from app.core.security import decrypt_token
from app.core.state_machine import BillingInactiveError, assert_billing_active
from app.services.notify import OwnerEmail, send_owner_email
from app.services.usage import usage_context
from app.services.whatsapp_v4 import WhatsAppAPIError, WhatsAppCloudClient

logger = logging.getLogger(__name__)

ReminderKind = Literal["day_before", "2h"]

DAY_BEFORE_WINDOW = (timedelta(hours=20), timedelta(hours=28))
TWO_HOUR_WINDOW = (timedelta(hours=1, minutes=30), timedelta(hours=2, minutes=30))
QUIET_START = time(21, 0)
QUIET_END = time(8, 0)


@dataclass(slots=True)
class DueReminder:
    kind: ReminderKind
    appointment: Appointment
    tenant: Tenant
    lead: Lead | None


def _tz(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        return ZoneInfo("Asia/Kolkata")


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def in_quiet_hours(now: datetime, tz_name: str | None) -> bool:
    local = _aware(now).astimezone(_tz(tz_name)).time()
    return local >= QUIET_START or local < QUIET_END


def reminder_kind_due(appt: Appointment, tenant: Tenant, now: datetime) -> ReminderKind | None:
    """Which reminder (if any) should go out for this appointment right now."""
    if appt.status != AppointmentStatus.CONFIRMED:
        return None
    if (getattr(appt, "kind", None) or "booking") != "booking":
        return None
    if in_quiet_hours(now, tenant.timezone):
        return None

    until_start = _aware(appt.start_time) - _aware(now)
    if until_start <= timedelta(0):
        return None
    if (
        TWO_HOUR_WINDOW[0] <= until_start <= TWO_HOUR_WINDOW[1]
        and appt.reminder_2h_sent_at is None
    ):
        return "2h"
    if (
        DAY_BEFORE_WINDOW[0] <= until_start <= DAY_BEFORE_WINDOW[1]
        and appt.reminder_day_before_sent_at is None
    ):
        return "day_before"
    return None


def due_reminders(
    rows: list[tuple[Appointment, Tenant, Lead | None]], now: datetime
) -> list[DueReminder]:
    out: list[DueReminder] = []
    for appt, tenant, lead in rows:
        kind = reminder_kind_due(appt, tenant, now)
        if kind is not None:
            out.append(DueReminder(kind=kind, appointment=appt, tenant=tenant, lead=lead))
    return out


def _customer_phone(item: DueReminder) -> str | None:
    if item.appointment.customer_phone:
        return item.appointment.customer_phone
    if item.lead is not None:
        return effective_contact_phone(item.lead)
    return None


def _customer_name(item: DueReminder) -> str | None:
    return item.appointment.customer_name or (item.lead.customer_name if item.lead else None)


def _fmt_when(item: DueReminder) -> str:
    local = _aware(item.appointment.start_time).astimezone(_tz(item.tenant.timezone))
    return local.strftime("%a %d %b, %I:%M %p")


def build_customer_message(item: DueReminder) -> str:
    name = _customer_name(item)
    greet = f"Hi {name}," if name else "Hi,"
    lead_in = "tomorrow" if item.kind == "day_before" else "in about 2 hours"
    return (
        f"{greet} a reminder of your {item.appointment.service_name} appointment "
        f"at {item.tenant.business_name} {lead_in} ({_fmt_when(item)}). "
        "Reply here if you need to change it."
    )


def build_owner_reminder_email(tenant: Tenant, items: list[DueReminder]) -> OwnerEmail:
    lines = [
        f"Upcoming appointments at {tenant.business_name} to remind customers about.",
        "Automatic WhatsApp sending is coming soon, so please send these reminders yourself.",
        "",
    ]
    for item in sorted(items, key=lambda i: i.appointment.start_time):
        label = "Tomorrow" if item.kind == "day_before" else "In ~2 hours"
        lines.append(
            f"- {label}: {_fmt_when(item)} — {item.appointment.service_name} — "
            f"{_customer_name(item) or 'Customer'} ({_customer_phone(item) or 'no phone'})"
        )
    lines += ["", "Automatic WhatsApp reminders are coming soon."]
    return OwnerEmail(
        to=tenant.owner_email,
        subject=f"Reminder list: {len(items)} upcoming appointment(s)",
        body="\n".join(lines),
    )


def _mark_sent(item: DueReminder, now: datetime) -> None:
    if item.kind == "day_before":
        item.appointment.reminder_day_before_sent_at = now
    else:
        item.appointment.reminder_2h_sent_at = now


def _whatsapp_ready(tenant: Tenant) -> bool:
    return bool(tenant.whatsapp_phone_id and tenant.whatsapp_access_token)


async def run_reminder_batch(
    db: AsyncSession,
    *,
    settings: Settings,
    now_utc: datetime | None = None,
    wa_client: WhatsAppCloudClient | None = None,
    http_client: Any = None,
) -> dict[str, Any]:
    now = _aware(now_utc or datetime.now(timezone.utc))
    stmt = (
        select(Appointment, Tenant, Lead)
        .join(Tenant, Appointment.tenant_id == Tenant.id)
        .outerjoin(Lead, Appointment.lead_id == Lead.id)
        .where(
            Appointment.status == AppointmentStatus.CONFIRMED,
            Appointment.kind == "booking",
            Appointment.start_time > now + TWO_HOUR_WINDOW[0],
            Appointment.start_time <= now + DAY_BEFORE_WINDOW[1],
            Tenant.is_suspended.is_(False),
            Tenant.plan_status.in_([PlanStatus.TRIAL, PlanStatus.ACTIVE]),
        )
    )
    raw_rows = [tuple(r) for r in (await db.execute(stmt)).all()]
    rows = []
    for appt, tenant, lead in raw_rows:
        if getattr(tenant, "is_suspended", False):
            continue
        try:
            assert_billing_active(tenant, now_utc=now)
        except BillingInactiveError:
            continue
        rows.append((appt, tenant, lead))
    due = due_reminders(rows, now)  # type: ignore[arg-type]

    whatsapp_sent = 0
    emailed = 0
    failed = 0
    email_batches: dict[Any, list[DueReminder]] = defaultdict(list)

    for item in due:
        phone = _customer_phone(item)
        if _whatsapp_ready(item.tenant) and wa_client is not None and phone:
            try:
                with usage_context(tenant_id=item.tenant.id, agent_name="reminder"):
                    await wa_client.send_text_message(
                        phone_number_id=item.tenant.whatsapp_phone_id or "",
                        access_token=decrypt_token(item.tenant.whatsapp_access_token or "", settings),
                        to_phone=phone,
                        body=build_customer_message(item),
                    )
            except (WhatsAppAPIError, httpx.HTTPError) as exc:
                # Fall back to the owner email so the reminder is not lost.
                logger.warning(
                    "WhatsApp reminder failed for appointment %s: %s", item.appointment.id, exc
                )
                email_batches[item.tenant.id].append(item)
                continue
            _mark_sent(item, now)
            whatsapp_sent += 1
        else:
            email_batches[item.tenant.id].append(item)

    for items in email_batches.values():
        tenant = items[0].tenant
        with usage_context(tenant_id=tenant.id, agent_name="reminder"):
            ok = await send_owner_email(
                build_owner_reminder_email(tenant, items),
                settings=settings,
                http_client=http_client,
            )
        if ok:
            for item in items:
                _mark_sent(item, now)
            emailed += len(items)
        else:
            failed += len(items)

    await db.commit()
    return {
        "status": "ok",
        "scanned": len(rows),
        "due": len(due),
        "whatsapp_sent": whatsapp_sent,
        "emailed_to_owner": emailed,
        "failed": failed,
    }
