"""Billing service for Razorpay Subscriptions (India) and Dodo Payments (Global MoR)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.models import Message, PlanStatus, Tenant
from app.core.state_machine import is_billing_active

BillingProvider = Literal["razorpay", "dodo"]

PLAN_CATALOG: dict[str, list[dict[str, Any]]] = {
    "razorpay": [
        {
            "provider": "razorpay",
            "tier": "starter",
            "name": "Starter (India)",
            "currency": "INR",
            "monthly_amount": 999,
            "trial_amount": 1,
            "trial_days": 7,
            "summary": "₹1 UPI AutoPay 7-day trial, then ₹999/mo. Up to 1,000 WhatsApp conversations/mo, 50 follow-ups/mo.",
        },
        {
            "provider": "razorpay",
            "tier": "pro",
            "name": "Pro (India)",
            "currency": "INR",
            "monthly_amount": 2499,
            "trial_amount": 1,
            "trial_days": 7,
            "summary": "₹1 UPI AutoPay 7-day trial, then ₹2,499/mo. Unlimited leads and follow-ups (fair use), calendar sync, daily digest & ROI report.",
        },
    ],
    "dodo": [
        {
            "provider": "dodo",
            "tier": "starter",
            "name": "Starter (Global)",
            "currency": "USD",
            "monthly_amount": 39,
            "trial_amount": 0,
            "trial_days": 7,
            "summary": "7-day trial, then $39/mo via Dodo Payments MoR.",
        },
        {
            "provider": "dodo",
            "tier": "pro",
            "name": "Pro (Global)",
            "currency": "USD",
            "monthly_amount": 89,
            "trial_amount": 0,
            "trial_days": 7,
            "summary": "7-day trial, then $89/mo via Dodo Payments MoR. Unlimited leads & calendar sync.",
        },
    ],
}

# Features that need the Pro tier. Single source of truth (web mirrors it in lib/plans.ts).
PRO_FEATURES: frozenset[str] = frozenset({"gcal_sync", "owner_reports"})

# Starter gets a taste of automatic follow-ups; Pro is unlimited. Mirrored in web/src/lib/plans.ts.
STARTER_FOLLOWUP_LIMIT = 50

GCAL_PRO_MESSAGE = "Google Calendar sync is a Pro feature. Upgrade to Pro to connect."


def tenant_has_feature(tenant: Tenant, feature: str) -> bool:
    """True when the tenant's plan tier includes ``feature``."""
    if feature in PRO_FEATURES:
        return (tenant.plan_tier or "starter").lower() == "pro"
    return True


def followup_limit_for(tenant: Tenant) -> int | None:
    """Monthly automatic follow-up allowance; None means unlimited (Pro)."""
    if (tenant.plan_tier or "starter").lower() == "pro":
        return None
    return STARTER_FOLLOWUP_LIMIT


async def followups_used_this_month(
    db: AsyncSession, tenant_id: uuid.UUID, now: datetime | None = None
) -> int:
    """Automatic chaser follow-ups sent by this tenant since the 1st of the current UTC month."""
    current = (now or datetime.now(UTC)).astimezone(UTC)
    month_start = current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    count_stmt = select(func.count()).select_from(Message).where(
        Message.tenant_id == tenant_id,
        Message.agent_name == "4_chaser",
        Message.created_at >= month_start,
    )
    return int((await db.execute(count_stmt)).scalar_one() or 0)


RAZORPAY_EVENT_STATUS_MAP: dict[str, PlanStatus] = {
    "subscription.authenticated": PlanStatus.TRIAL,
    "subscription.activated": PlanStatus.ACTIVE,
    "subscription.charged": PlanStatus.ACTIVE,
    "subscription.pending": PlanStatus.PAST_DUE,
    "subscription.halted": PlanStatus.PAST_DUE,
    "subscription.cancelled": PlanStatus.CANCELLED,
    "subscription.completed": PlanStatus.EXPIRED,
    "subscription.expired": PlanStatus.EXPIRED,
}

DODO_EVENT_STATUS_MAP: dict[str, PlanStatus] = {
    "subscription.active": PlanStatus.ACTIVE,
    "subscription.renewed": PlanStatus.ACTIVE,
    "subscription.on_hold": PlanStatus.PAST_DUE,
    "subscription.failed": PlanStatus.PAST_DUE,
    "payment.failed": PlanStatus.PAST_DUE,
    "subscription.cancelled": PlanStatus.CANCELLED,
    "subscription.expired": PlanStatus.EXPIRED,
}


@dataclass(slots=True)
class BillingTransitionResult:
    matched: bool
    provider: BillingProvider
    event_type: str
    tenant_id: uuid.UUID | None
    previous_status: PlanStatus | None
    new_status: PlanStatus | None
    billing_active: bool


def compute_razorpay_signature(raw_body: bytes, webhook_secret: str) -> str:
    return hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def verify_razorpay_signature(
    raw_body: bytes,
    signature_header: str | None,
    webhook_secret: str,
) -> bool:
    """Verify Razorpay X-Razorpay-Signature (HMAC-SHA256 hex)."""
    if not signature_header or not webhook_secret:
        return False
    expected = compute_razorpay_signature(raw_body, webhook_secret)
    return hmac.compare_digest(signature_header.strip(), expected)


def compute_dodo_signature(
    raw_body: bytes,
    webhook_secret: str,
    *,
    webhook_id: str | None = None,
    webhook_timestamp: str | None = None,
) -> str:
    """Compute Dodo Payments signature (Standard Webhooks v1,<base64> or raw HMAC-SHA256 hex)."""
    if webhook_id and webhook_timestamp:
        signed_payload = f"{webhook_id}.{webhook_timestamp}.".encode("utf-8") + raw_body
        secret_str = webhook_secret.removeprefix("whsec_")
        try:
            key_bytes = base64.b64decode(secret_str)
        except Exception:
            key_bytes = webhook_secret.encode("utf-8")
        sig_b64 = base64.b64encode(
            hmac.new(key_bytes, signed_payload, hashlib.sha256).digest()
        ).decode("utf-8")
        return f"v1,{sig_b64}"

    return hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def verify_dodo_signature(
    raw_body: bytes,
    signature_header: str | None,
    webhook_secret: str,
    *,
    webhook_id: str | None = None,
    webhook_timestamp: str | None = None,
) -> bool:
    """Verify Dodo Payments webhook signature (supports Standard Webhooks and hex HMAC-SHA256)."""
    if not signature_header or not webhook_secret:
        return False

    header = signature_header.strip()
    if webhook_id and webhook_timestamp:
        expected_sw = compute_dodo_signature(
            raw_body,
            webhook_secret,
            webhook_id=webhook_id,
            webhook_timestamp=webhook_timestamp,
        )
        for token in header.split(" "):
            if hmac.compare_digest(token.strip(), expected_sw):
                return True

    expected_hex = hmac.new(
        webhook_secret.encode("utf-8"), raw_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(header, expected_hex)


async def _find_tenant_for_billing(
    db: AsyncSession,
    *,
    tenant_id_str: str | None,
    subscription_id: str | None,
) -> Tenant | None:
    if tenant_id_str:
        try:
            tid = uuid.UUID(str(tenant_id_str))
        except ValueError:
            tid = None
        if tid is not None:
            res = await db.execute(select(Tenant).where(Tenant.id == tid))
            tenant = res.scalar_one_or_none()
            if tenant is not None:
                return tenant

    if subscription_id:
        res = await db.execute(
            select(Tenant).where(Tenant.billing_subscription_id == subscription_id)
        )
        return res.scalar_one_or_none()

    return None


async def apply_billing_event(
    db: AsyncSession,
    *,
    provider: BillingProvider,
    event_type: str,
    tenant_id_str: str | None = None,
    subscription_id: str | None = None,
    customer_id: str | None = None,
    plan_tier: str | None = None,
) -> BillingTransitionResult:
    """Apply a verified Razorpay or Dodo webhook event to a tenant's plan_status."""
    status_map = (
        RAZORPAY_EVENT_STATUS_MAP if provider == "razorpay" else DODO_EVENT_STATUS_MAP
    )
    target_status = status_map.get(event_type)

    tenant = await _find_tenant_for_billing(
        db,
        tenant_id_str=tenant_id_str,
        subscription_id=subscription_id,
    )
    if tenant is None or target_status is None:
        return BillingTransitionResult(
            matched=False,
            provider=provider,
            event_type=event_type,
            tenant_id=tenant.id if tenant else None,
            previous_status=tenant.plan_status if tenant else None,
            new_status=tenant.plan_status if tenant else None,
            billing_active=is_billing_active(tenant.plan_status) if tenant else False,
        )

    previous_status = tenant.plan_status
    tenant.billing_provider = provider
    if subscription_id:
        tenant.billing_subscription_id = subscription_id
    if customer_id:
        tenant.billing_customer_id = customer_id
    if plan_tier:
        tenant.plan_tier = plan_tier
    tenant.plan_status = target_status
    if target_status == PlanStatus.TRIAL and tenant.trial_ends_at is None:
        tenant.trial_ends_at = datetime.now(UTC) + timedelta(days=7)

    await db.commit()
    return BillingTransitionResult(
        matched=True,
        provider=provider,
        event_type=event_type,
        tenant_id=tenant.id,
        previous_status=previous_status,
        new_status=tenant.plan_status,
        billing_active=is_billing_active(tenant.plan_status),
    )


def estimate_tenant_mrr_usd(tenant: Tenant) -> float:
    """Estimate normalized monthly recurring revenue in USD for founder admin reporting."""
    if tenant.plan_status != PlanStatus.ACTIVE:
        return 0.0
    if tenant.billing_provider == "dodo":
        return 89.0 if tenant.plan_tier == "pro" else 39.0
    # Razorpay INR converted at ~84 INR/USD for unified MRR display
    inr = 2499.0 if tenant.plan_tier == "pro" else 999.0
    return round(inr / 84.0, 2)


def estimate_tenant_mrr_inr(tenant: Tenant) -> float:
    """Estimate monthly recurring revenue in INR for Razorpay active tenants."""
    if tenant.plan_status != PlanStatus.ACTIVE:
        return 0.0
    if tenant.billing_provider == "dodo":
        usd = 89.0 if tenant.plan_tier == "pro" else 39.0
        return round(usd * 84.0, 2)
    return 2499.0 if tenant.plan_tier == "pro" else 999.0
