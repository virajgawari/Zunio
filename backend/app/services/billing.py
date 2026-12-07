"""Billing service for Razorpay Subscriptions (India) and Dodo Payments (Global MoR)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.models import PlanStatus, Tenant
from app.core.state_machine import is_billing_active

BillingProvider = Literal["razorpay", "dodo"]

# Monthly AI-reply allowance per tier (an "AI reply" = one outbound message written by the agents).
# Mirrored by hand in web/src/lib/plans.ts - keep both in sync in the same commit.
TIER_REPLY_LIMITS: dict[str, int] = {"starter": 5000, "growth": 12000, "business": 30000}

# Website-sync page cap per tier (pages the crawler may scan and learn from).
CRAWL_PAGE_LIMITS: dict[str, int] = {"starter": 50, "growth": 200, "business": 1000}
TRIAL_CRAWL_PAGE_LIMIT = 10

# Active knowledge_chunks cap per tier.
KNOWLEDGE_CHUNK_LIMITS: dict[str, int] = {"starter": 150, "growth": 500, "business": 2000}

# Unlimited founder test account sentinel & caps.
FOUNDER_UNLIMITED_SUBSCRIPTION_ID = "founder_test_unlimited"
UNLIMITED_REPLY_LIMIT = 10_000_000
UNLIMITED_CRAWL_PAGE_LIMIT = 10_000
UNLIMITED_KNOWLEDGE_CHUNK_LIMIT = 100_000


def is_unlimited_account(tenant: Tenant) -> bool:
    """True when the tenant is an internal unlimited founder/test account."""
    return getattr(tenant, "billing_subscription_id", None) == FOUNDER_UNLIMITED_SUBSCRIPTION_ID

# Optional extra replies, valid until the end of the current UTC month (no rollover).
ADDON_PACK: dict[str, int] = {"replies": 1000, "inr": 299, "usd": 5}

_TIER_PRICES: dict[str, dict[str, int]] = {
    "starter": {"INR": 2499, "USD": 49},
    "growth": {"INR": 4999, "USD": 99},
    "business": {"INR": 9999, "USD": 199},
}
_TIER_LABELS = {"starter": "Starter", "growth": "Growth", "business": "Business"}
_TIER_BLURBS = {
    "starter": "website chat, booking link & QR, unlimited follow-ups, website sync up to 50 pages.",
    "growth": "everything in Starter, weekly owner report, website sync up to 200 pages.",
    "business": "everything in Growth for high-volume businesses, website sync up to 1000 pages.",
}


def normalize_tier(tier: str | None) -> str:
    """Map stored/legacy tier names onto the current catalog ('pro' -> 'growth')."""
    value = (tier or "starter").strip().lower()
    if value == "pro":
        return "growth"
    return value if value in TIER_REPLY_LIMITS else "starter"


def _catalog_entry(provider: BillingProvider, tier: str) -> dict[str, Any]:
    inr = provider == "razorpay"
    cur = "INR" if inr else "USD"
    amount = _TIER_PRICES[tier][cur]
    limit = f"{TIER_REPLY_LIMITS[tier]:,}"
    shown = f"₹{amount:,}" if inr else f"${amount}"
    lead = "₹1 UPI AutoPay 7-day trial, then" if inr else "7-day trial, then"
    return {
        "provider": provider,
        "tier": tier,
        "name": f"{_TIER_LABELS[tier]} ({'India' if inr else 'Global'})",
        "currency": cur,
        "monthly_amount": amount,
        "trial_amount": 1 if inr else 0,
        "trial_days": 7,
        "monthly_replies": TIER_REPLY_LIMITS[tier],
        "summary": f"{lead} {shown}/mo. {limit} AI replies/mo, {_TIER_BLURBS[tier]}",
    }


PLAN_CATALOG: dict[str, list[dict[str, Any]]] = {
    provider: [_catalog_entry(provider, tier) for tier in TIER_REPLY_LIMITS]
    for provider in ("razorpay", "dodo")
}

# Features that need Growth or above. Single source of truth (web mirrors it in lib/plans.ts).
PRO_FEATURES: frozenset[str] = frozenset({"owner_reports"})

GCAL_PRO_MESSAGE = "Google Calendar sync is coming soon."


def tenant_has_feature(tenant: Tenant, feature: str) -> bool:
    """True when the tenant's plan tier includes ``feature``."""
    if is_unlimited_account(tenant):
        return True
    if feature in PRO_FEATURES:
        return normalize_tier(tenant.plan_tier) != "starter"
    return True


def is_unpaid_trial(tenant: Tenant) -> bool:
    """True when the tenant is on a trial without an active payment subscription."""
    return tenant.plan_status == PlanStatus.TRIAL and not tenant.billing_subscription_id


def crawl_page_limit_for(tenant: Tenant) -> int:
    """Pages the website crawler may scan for this tenant's plan."""
    if is_unlimited_account(tenant):
        return UNLIMITED_CRAWL_PAGE_LIMIT
    tier_cap = CRAWL_PAGE_LIMITS[normalize_tier(tenant.plan_tier)]
    if is_unpaid_trial(tenant):
        return min(TRIAL_CRAWL_PAGE_LIMIT, tier_cap)
    return tier_cap


def knowledge_chunk_limit_for(tenant: Tenant) -> int:
    """Maximum active knowledge_chunks allowed for this tenant's plan."""
    if is_unlimited_account(tenant):
        return UNLIMITED_KNOWLEDGE_CHUNK_LIMIT
    return KNOWLEDGE_CHUNK_LIMITS[normalize_tier(tenant.plan_tier)]


def next_tier_info(tenant: Tenant) -> dict[str, Any]:
    """Current tier and the next paid tier with its crawl cap (for the website-scan upgrade nudge)."""
    tiers = list(CRAWL_PAGE_LIMITS)
    tier = normalize_tier(tenant.plan_tier)
    i = tiers.index(tier)
    nxt = tiers[i + 1] if i + 1 < len(tiers) else None
    return {
        "plan_tier": tier,
        "next_tier": nxt,
        "next_tier_label": _TIER_LABELS[nxt] if nxt else None,
        "next_tier_page_limit": CRAWL_PAGE_LIMITS[nxt] if nxt else None,
    }


def price_hint(
    provider: BillingProvider,
    *,
    billing_live: bool = True,
    requested_tier: str | None = None,
) -> str:
    """One-line price summary for the checkout hint (derived from the catalog, never hard-coded)."""
    if not billing_live:
        return (
            "Founder Pilot active — free 7-day trial, no card required. "
            "Online checkout will open when billing goes live."
        )
    if provider == "razorpay":
        prices = " / ".join(f"₹{_TIER_PRICES[t]['INR']:,}" for t in TIER_REPLY_LIMITS)
        return f"Razorpay ₹1 UPI AutoPay mandate ready (7-day trial -> {prices} per month)."
    prices = " / ".join(f"${_TIER_PRICES[t]['USD']}" for t in TIER_REPLY_LIMITS)
    return f"Dodo Payments Global MoR subscription ready (7-day trial -> {prices} per month)."


def current_month_key(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m")


def reply_limit_for(tenant: Tenant, now: datetime | None = None) -> int:
    """Plan allowance plus any add-on replies bought for the current month."""
    if is_unlimited_account(tenant):
        return UNLIMITED_REPLY_LIMIT
    base = TIER_REPLY_LIMITS[normalize_tier(tenant.plan_tier)]
    addon = int(getattr(tenant, "addon_replies", 0) or 0)
    if addon and getattr(tenant, "addon_month", None) == current_month_key(now):
        base += addon
    return base


def credit_addon_replies(tenant: Tenant, packs: int = 1, now: datetime | None = None) -> int:
    """Add ``packs`` x ADDON_PACK replies to this month's allowance; returns the new add-on total."""
    month = current_month_key(now)
    existing = int(tenant.addon_replies or 0) if tenant.addon_month == month else 0
    tenant.addon_replies = existing + ADDON_PACK["replies"] * max(1, packs)
    tenant.addon_month = month
    return tenant.addon_replies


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


USD_TO_INR_RATE: float = 84.0


def usd_to_inr(amount_usd: float, digits: int = 4) -> float:
    """Convert a USD amount to INR using USD_TO_INR_RATE."""
    return round(float(amount_usd or 0) * USD_TO_INR_RATE, digits)


def estimate_tenant_mrr_usd(tenant: Tenant) -> float:
    """Estimate normalized monthly recurring revenue in USD for founder admin reporting."""
    if is_unlimited_account(tenant) or tenant.plan_status != PlanStatus.ACTIVE:
        return 0.0
    if tenant.billing_provider == "dodo":
        return float(_TIER_PRICES[normalize_tier(tenant.plan_tier)]["USD"])
    # Razorpay INR converted at USD_TO_INR_RATE for unified MRR display
    inr = float(_TIER_PRICES[normalize_tier(tenant.plan_tier)]["INR"])
    return round(inr / USD_TO_INR_RATE, 2)


def estimate_tenant_mrr_inr(tenant: Tenant) -> float:
    """Estimate monthly recurring revenue in INR for Razorpay active tenants."""
    if is_unlimited_account(tenant) or tenant.plan_status != PlanStatus.ACTIVE:
        return 0.0
    if tenant.billing_provider == "dodo":
        usd = float(_TIER_PRICES[normalize_tier(tenant.plan_tier)]["USD"])
        return round(usd * USD_TO_INR_RATE, 2)
    return float(_TIER_PRICES[normalize_tier(tenant.plan_tier)]["INR"])
