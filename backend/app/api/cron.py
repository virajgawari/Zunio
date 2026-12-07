"""Internal Cron Endpoints (Agent 4 Chaser & Agent 6 Daily Digest)."""

from __future__ import annotations

import hmac
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.chaser_agent import (
    CHASABLE_STATES,
    apply_chaser_step,
    evaluate_chaser_eligibility,
    run_chaser_agent,
)
from app.agents.schemas import ChaserInput
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import (
    AutomationMode,
    Lead,
    Message,
    MessageDirection,
    PlanStatus,
    Tenant,
)
from app.core.rate_limit import check_monthly_token_cap
from app.core.security import decrypt_token
from app.core.state_machine import BillingInactiveError, assert_billing_active
from app.services.business_profile import booking_on
from app.services.crawler import run_crawl_batch
from app.services.llm_client import MultiProviderLLMClient, get_llm_client
from app.services.owner_reports import run_owner_reports_batch
from app.services.reminders import run_reminder_batch
from app.services.usage import usage_context
from app.services.whatsapp_v4 import WhatsAppCloudClient

router = APIRouter(prefix="/api/cron", tags=["cron"])


def get_cron_whatsapp_client() -> WhatsAppCloudClient:
    return WhatsAppCloudClient()


def get_cron_crawl_runner() -> Callable[[], Awaitable[dict[str, int]]]:
    return run_crawl_batch


def get_cron_llm_client() -> MultiProviderLLMClient:
    return get_llm_client()


def _verify_cron_secret(
    x_cron_secret: str | None = Header(default=None, alias="X-Cron-Secret"),
    settings: Settings = Depends(get_settings),
) -> None:
    expected = (settings.cron_secret or "").strip()
    if not expected or x_cron_secret is None or not hmac.compare_digest(x_cron_secret, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid X-Cron-Secret header.",
        )


async def run_chaser_batch(
    db: AsyncSession,
    *,
    now_utc: datetime | None = None,
    llm_client: MultiProviderLLMClient | None = None,
    wa_client: WhatsAppCloudClient | None = None,
) -> dict[str, Any]:
    """Scan active leads in QUALIFYING/SLOT_PROPOSED and send eligible 2h/24h/72h nudges."""
    now = now_utc or datetime.now(timezone.utc)
    stmt = (
        select(Lead, Tenant)
        .join(Tenant, Lead.tenant_id == Tenant.id)
        .where(
            Lead.state.in_(list(CHASABLE_STATES)),
            Lead.chaser_step < 3,
            Lead.is_test.is_(False),
            Tenant.is_suspended.is_(False),
            Tenant.plan_status.in_([PlanStatus.TRIAL, PlanStatus.ACTIVE]),
        )
    )
    rows = list((await db.execute(stmt)).all())

    sent_count = 0
    skipped_count = 0
    cold_count = 0

    for lead, tenant in rows:
        if getattr(tenant, "is_suspended", False):
            skipped_count += 1
            continue
        try:
            assert_billing_active(tenant, now_utc=now)
        except BillingInactiveError:
            skipped_count += 1
            continue
        within_cap, _, _ = await check_monthly_token_cap(db, tenant=tenant)
        if not within_cap:
            skipped_count += 1
            continue
        next_step = evaluate_chaser_eligibility(tenant, lead, now_utc=now)
        if next_step is None:
            skipped_count += 1
            continue

        last_msg_stmt = (
            select(Message.content)
            .where(
                Message.tenant_id == tenant.id,
                Message.lead_id == lead.id,
                Message.direction.in_([MessageDirection.OUTBOUND, MessageDirection.DRAFT]),
            )
            .order_by(Message.created_at.desc())
            .limit(1)
        )
        last_assistant = (await db.execute(last_msg_stmt)).scalar_one_or_none() or ""

        chaser_res = await run_chaser_agent(
            ChaserInput(
                tenant_id=tenant.id,
                lead_id=lead.id,
                business_name=tenant.business_name,
                detected_language=lead.preferred_language,  # type: ignore[arg-type]
                chaser_step=next_step,
                interested_service=lead.interested_service,
                last_assistant_message=last_assistant,
                booking_enabled=booking_on(tenant),
            ),
            current_state=lead.state,
            llm_client=llm_client,
        )

        followup_text = chaser_res.data.followup_message
        apply_chaser_step(lead, next_step=next_step, now_utc=now)
        if next_step >= 3:
            cold_count += 1

        direction = (
            MessageDirection.DRAFT
            if tenant.automation_mode == AutomationMode.DRAFT
            else MessageDirection.OUTBOUND
        )
        sent_wamid: str | None = None
        if (
            tenant.automation_mode == AutomationMode.AUTOPILOT
            and wa_client is not None
            and tenant.whatsapp_phone_id
            and tenant.whatsapp_access_token
        ):
            with usage_context(tenant_id=tenant.id, lead_id=lead.id, agent_name="4_chaser"):
                sent_wamid = await wa_client.send_text_message(
                    phone_number_id=tenant.whatsapp_phone_id,
                    access_token=decrypt_token(tenant.whatsapp_access_token),
                    to_phone=lead.customer_phone,
                    body=followup_text,
                )

        db.add(
            Message(
                id=uuid.uuid4(),
                tenant_id=tenant.id,
                lead_id=lead.id,
                direction=direction,
                content=followup_text,
                agent_name="4_chaser",
                whatsapp_msg_id=sent_wamid,
                critic_verdict="skipped",
                token_usage=chaser_res.token_usage,
            )
        )
        sent_count += 1

    await db.commit()
    return {
        "status": "ok",
        "scanned": len(rows),
        "sent": sent_count,
        "skipped": skipped_count,
        "marked_cold": cold_count,
    }


async def expire_overdue_trials(
    db: AsyncSession,
    *,
    now_utc: datetime | None = None,
) -> int:
    """Flip TRIAL tenants whose trial_ends_at has passed to EXPIRED."""
    now = now_utc or datetime.now(timezone.utc)
    stmt = select(Tenant).where(
        Tenant.plan_status == PlanStatus.TRIAL,
        Tenant.trial_ends_at.is_not(None),
        Tenant.trial_ends_at < now,
    )
    overdue = list((await db.execute(stmt)).scalars().all())
    for tenant in overdue:
        tenant.plan_status = PlanStatus.EXPIRED
    if overdue:
        await db.commit()
    return len(overdue)


@router.post("/reminders", dependencies=[Depends(_verify_cron_secret)])
async def trigger_reminders_cron(
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    wa_client: WhatsAppCloudClient = Depends(get_cron_whatsapp_client),
) -> dict[str, Any]:
    """Send due day-before / 2h appointment reminders (Task 7.6). Run every 15 min."""
    return await run_reminder_batch(db, settings=settings, wa_client=wa_client)


@router.post("/owner-reports", dependencies=[Depends(_verify_cron_secret)])
async def trigger_owner_reports_cron(
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    wa_client: WhatsAppCloudClient = Depends(get_cron_whatsapp_client),
) -> dict[str, Any]:
    """Pro-plan daily digest (9 PM local) and weekly ROI report (Mon 9 AM local). Run every 15 min."""
    expired = await expire_overdue_trials(db)
    result = await run_owner_reports_batch(db, settings=settings, wa_client=wa_client)
    result["trials_expired"] = expired
    return result


@router.post("/expire-trials", dependencies=[Depends(_verify_cron_secret)])
async def trigger_expire_trials_cron(
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Mark overdue trial accounts as EXPIRED."""
    expired = await expire_overdue_trials(db)
    return {"status": "ok", "trials_expired": expired}


@router.post("/run-chaser", dependencies=[Depends(_verify_cron_secret)])
async def trigger_chaser_cron(
    db: AsyncSession = Depends(get_db),
    llm_client: MultiProviderLLMClient = Depends(get_cron_llm_client),
    wa_client: WhatsAppCloudClient = Depends(get_cron_whatsapp_client),
) -> dict[str, Any]:
    """Scheduled endpoint to run Agent 4 Autonomous Chaser across active tenants."""
    return await run_chaser_batch(db, llm_client=llm_client, wa_client=wa_client)


@router.post("/crawl", dependencies=[Depends(_verify_cron_secret)])
async def trigger_crawl_cron(
    runner: Callable[[], Awaitable[dict[str, int]]] = Depends(get_cron_crawl_runner),
) -> dict[str, Any]:
    """Advance running website scans (resumes work lost to restarts). Returns within ~45s."""
    return {"status": "ok", **(await runner())}
