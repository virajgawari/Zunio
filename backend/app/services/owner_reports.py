"""Pro-plan owner reports: 9 PM daily digest and Monday 9 AM weekly ROI report.

Delivered on WhatsApp first, falling back to the owner's email. The cron endpoint runs every
15 minutes, so ``tenants.last_digest_on`` / ``last_roi_report_on`` (local dates) dedupe sends.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.digest_agent import (
    DailyDigestMetrics,
    WeeklyRoiMetrics,
    format_daily_digest,
    format_weekly_roi_report,
)
from app.core.config import Settings
from app.core.models import Lead, LeadState, PlanStatus, Tenant
from app.core.security import decrypt_token
from app.services.billing import tenant_has_feature
from app.services.escalation import normalize_wa_phone
from app.services.notify import OwnerEmail, send_owner_email
from app.services.roi import compute_roi_stats
from app.services.usage import usage_context
from app.services.whatsapp_v4 import WhatsAppAPIError, WhatsAppCloudClient

logger = logging.getLogger(__name__)

DIGEST_HOUR = 21
WEEKLY_REPORT_HOUR = 9
MONDAY = 0


def _tenant_tz(tenant: Tenant) -> ZoneInfo:
    try:
        return ZoneInfo(tenant.timezone or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        return ZoneInfo("Asia/Kolkata")


def _local_window(local_day: date, tz: ZoneInfo, days: int = 1) -> tuple[datetime, datetime]:
    start = datetime.combine(local_day, time.min, tzinfo=tz)
    end = datetime.combine(local_day + timedelta(days=days), time.min, tzinfo=tz)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


async def _leads(db: AsyncSession, tenant: Tenant) -> list[Lead]:
    return list(
        (
            await db.execute(
                select(Lead).where(Lead.tenant_id == tenant.id, Lead.is_test.is_(False))
            )
        )
        .scalars()
        .all()
    )


def _created_between(lead: Lead, since: datetime, until: datetime) -> bool:
    created = lead.created_at
    if created is None:
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return since <= created < until


async def build_daily_metrics(
    db: AsyncSession, tenant: Tenant, local_day: date
) -> DailyDigestMetrics:
    tz = _tenant_tz(tenant)
    since, until = _local_window(local_day, tz)
    leads = await _leads(db, tenant)
    roi = await compute_roi_stats(db, tenant, since, until, leads=leads, messages=[])
    return DailyDigestMetrics(
        business_name=tenant.business_name,
        date_label=local_day.strftime("%d %b"),
        leads_handled=sum(1 for lead in leads if _created_between(lead, since, until)),
        appointments_booked=roi.confirmed_appointments,
        escalations=sum(
            1
            for lead in leads
            if lead.state == LeadState.ESCALATED
            and not (lead.escalation_reason or "").startswith("off_topic:")
        ),
        estimated_revenue_saved=roi.confirmed_bookings_value,
        currency=roi.bookings_currency,
    )


async def build_weekly_metrics(
    db: AsyncSession, tenant: Tenant, week_start: date
) -> WeeklyRoiMetrics:
    """Seven local days starting at ``week_start`` (the previous Monday)."""
    tz = _tenant_tz(tenant)
    since, until = _local_window(week_start, tz, days=7)
    leads = await _leads(db, tenant)
    roi = await compute_roi_stats(db, tenant, since, until, leads=leads)
    last_day = week_start + timedelta(days=6)
    return WeeklyRoiMetrics(
        business_name=tenant.business_name,
        period_label=f"{week_start.strftime('%d %b')} – {last_day.strftime('%d %b')}",
        leads_handled=sum(1 for lead in leads if _created_between(lead, since, until)),
        bookings_won=roi.confirmed_appointments,
        bookings_value=roi.confirmed_bookings_value,
        after_hours_bookings=roi.after_hours_bookings_count,
        after_hours_value=roi.after_hours_bookings_value,
        price_guardrails=roi.price_guardrails_triggered,
        reminders_sent=roi.reminders_sent,
        currency=roi.bookings_currency,
    )


async def send_to_owner(
    tenant: Tenant,
    *,
    text: str,
    subject: str,
    wa_client: WhatsAppCloudClient | None,
    settings: Settings,
    http_client: Any = None,
) -> str | None:
    """Send ``text`` to the owner. Returns "whatsapp", "email" or None when nothing got through."""
    phone = normalize_wa_phone(tenant.owner_whatsapp_phone or "")
    if wa_client is not None and tenant.whatsapp_phone_id and tenant.whatsapp_access_token and phone:
        try:
            with usage_context(tenant_id=tenant.id, agent_name="6_digest"):
                await wa_client.send_text_message(
                    phone_number_id=tenant.whatsapp_phone_id,
                    access_token=decrypt_token(tenant.whatsapp_access_token, settings),
                    to_phone=phone,
                    body=text,
                )
            return "whatsapp"
        except (WhatsAppAPIError, httpx.HTTPError) as exc:
            logger.warning("Owner report WhatsApp send failed for tenant %s: %s", tenant.id, exc)

    with usage_context(tenant_id=tenant.id, agent_name="6_digest"):
        ok = await send_owner_email(
            OwnerEmail(to=tenant.owner_email, subject=subject, body=text),
            settings=settings,
            http_client=http_client,
        )
    return "email" if ok else None


async def run_owner_reports_batch(
    db: AsyncSession,
    *,
    settings: Settings,
    now_utc: datetime | None = None,
    wa_client: WhatsAppCloudClient | None = None,
    http_client: Any = None,
) -> dict[str, Any]:
    now = now_utc or datetime.now(timezone.utc)
    stmt = select(Tenant).where(
        Tenant.plan_status.in_([PlanStatus.TRIAL, PlanStatus.ACTIVE]),
        Tenant.is_suspended.is_(False),
    )
    tenants = list((await db.execute(stmt)).scalars().all())

    digests_sent = 0
    roi_reports_sent = 0
    failed = 0

    for tenant in tenants:
        if not tenant_has_feature(tenant, "owner_reports"):
            continue
        local_now = now.astimezone(_tenant_tz(tenant))
        today = local_now.date()
        try:
            if local_now.hour == DIGEST_HOUR and tenant.last_digest_on != today:
                metrics = await build_daily_metrics(db, tenant, today)
                channel = await send_to_owner(
                    tenant,
                    text=format_daily_digest(metrics),
                    subject=f"Daily digest — {tenant.business_name}",
                    wa_client=wa_client,
                    settings=settings,
                    http_client=http_client,
                )
                if channel:
                    tenant.last_digest_on = today
                    digests_sent += 1
                else:
                    failed += 1

            if (
                local_now.weekday() == MONDAY
                and local_now.hour == WEEKLY_REPORT_HOUR
                and tenant.last_roi_report_on != today
            ):
                week_start = today - timedelta(days=7)
                weekly = await build_weekly_metrics(db, tenant, week_start)
                channel = await send_to_owner(
                    tenant,
                    text=format_weekly_roi_report(weekly),
                    subject=f"Weekly ROI report — {tenant.business_name}",
                    wa_client=wa_client,
                    settings=settings,
                    http_client=http_client,
                )
                if channel:
                    tenant.last_roi_report_on = today
                    roi_reports_sent += 1
                else:
                    failed += 1
            await db.commit()
        except Exception:  # one tenant must not stop the batch
            logger.exception("Owner report failed for tenant %s", tenant.id)
            await db.rollback()
            failed += 1

    return {
        "status": "ok",
        "tenants_scanned": len(tenants),
        "digests_sent": digests_sent,
        "roi_reports_sent": roi_reports_sent,
        "failed": failed,
    }
