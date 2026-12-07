"""Tests for Task 4.2: Razorpay Subscriptions & Dodo Payments Webhooks."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import AutomationMode, PlanStatus, Tenant
from app.core.state_machine import BillingInactiveError, assert_billing_active
from app.main import create_app
from app.services.billing import compute_dodo_signature, compute_razorpay_signature


class _FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalar_one_or_none(self) -> Any:
        return self._items[0] if self._items else None


class _BillingDB:
    def __init__(self, tenant: Tenant) -> None:
        self.tenant = tenant

    async def commit(self) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        params = stmt.compile().params
        tid = next((v for k, v in params.items() if k.startswith("id")), None)
        if tid is not None:
            return _FakeResult([self.tenant] if self.tenant.id == tid else [])
        sub_id = next((v for k, v in params.items() if "billing_subscription_id" in k), None)
        if sub_id is not None:
            return _FakeResult(
                [self.tenant] if self.tenant.billing_subscription_id == sub_id else []
            )
        return _FakeResult([])


def _make_tenant() -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name="SmileCare Dental",
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Ananya",
        owner_email="ananya@smilecare.in",
        owner_whatsapp_phone="+919820012345",
        automation_mode=AutomationMode.DRAFT,
        plan_tier="starter",
        plan_status=PlanStatus.TRIAL,
    )


def _make_client(tenant: Tenant) -> tuple[TestClient, Settings]:
    settings = Settings(
        razorpay_webhook_secret="rzp_test_secret_123",
        dodo_webhook_secret="dodo_test_secret_456",
    )
    db = _BillingDB(tenant)
    app = create_app()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app), settings


def test_razorpay_rejects_invalid_signature() -> None:
    tenant = _make_tenant()
    client, _ = _make_client(tenant)
    res = client.post(
        "/api/webhooks/razorpay",
        content=b'{"event":"subscription.activated"}',
        headers={"X-Razorpay-Signature": "bad-sig"},
    )
    assert res.status_code == 403


def test_razorpay_trial_to_active_and_past_due_blocks_ai() -> None:
    tenant = _make_tenant()
    client, settings = _make_client(tenant)

    # 1. subscription.activated -> ACTIVE
    activated_payload = {
        "event": "subscription.activated",
        "payload": {
            "subscription": {
                "entity": {
                    "id": "sub_rzp_001",
                    "customer_id": "cust_rzp_001",
                    "notes": {"tenant_id": str(tenant.id), "plan_tier": "pro"},
                }
            }
        },
    }
    raw = json.dumps(activated_payload).encode("utf-8")
    sig = compute_razorpay_signature(raw, settings.razorpay_webhook_secret)
    res = client.post(
        "/api/webhooks/razorpay",
        content=raw,
        headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"},
    )
    assert res.status_code == 200
    assert res.json()["plan_status"] == "active"
    assert res.json()["billing_active"] is True
    assert tenant.plan_status == PlanStatus.ACTIVE
    assert tenant.plan_tier == "growth"
    assert tenant.billing_provider == "razorpay"
    assert_billing_active(tenant)  # Allowed

    # 2. subscription.halted (lookup via billing_subscription_id) -> PAST_DUE -> blocks AI
    halted_payload = {
        "event": "subscription.halted",
        "payload": {
            "subscription": {
                "entity": {"id": "sub_rzp_001"}
            }
        },
    }
    raw_halted = json.dumps(halted_payload).encode("utf-8")
    sig_halted = compute_razorpay_signature(raw_halted, settings.razorpay_webhook_secret)
    res2 = client.post(
        "/api/webhooks/razorpay",
        content=raw_halted,
        headers={"X-Razorpay-Signature": sig_halted, "Content-Type": "application/json"},
    )
    assert res2.status_code == 200
    assert res2.json()["plan_status"] == "past_due"
    assert res2.json()["billing_active"] is False
    assert tenant.plan_status == PlanStatus.PAST_DUE

    with pytest.raises(BillingInactiveError):
        assert_billing_active(tenant)


def test_dodo_standard_webhook_active_and_expired_blocks_ai() -> None:
    tenant = _make_tenant()
    client, settings = _make_client(tenant)

    # 1. subscription.active with Standard Webhooks signature
    active_payload = {
        "type": "subscription.active",
        "data": {
            "subscription_id": "sub_dodo_999",
            "customer": {"customer_id": "cus_dodo_999"},
            "metadata": {"tenant_id": str(tenant.id), "plan_tier": "starter"},
        },
    }
    raw = json.dumps(active_payload).encode("utf-8")
    wh_id = "msg_001"
    wh_ts = "1758254144"
    sig = compute_dodo_signature(
        raw, settings.dodo_webhook_secret, webhook_id=wh_id, webhook_timestamp=wh_ts
    )
    res = client.post(
        "/api/webhooks/dodo",
        content=raw,
        headers={
            "webhook-id": wh_id,
            "webhook-timestamp": wh_ts,
            "webhook-signature": sig,
            "Content-Type": "application/json",
        },
    )
    assert res.status_code == 200
    assert res.json()["plan_status"] == "active"
    assert tenant.billing_provider == "dodo"
    assert_billing_active(tenant)

    # 2. subscription.expired -> EXPIRED -> blocks AI
    expired_payload = {
        "type": "subscription.expired",
        "data": {"subscription_id": "sub_dodo_999"},
    }
    raw_exp = json.dumps(expired_payload).encode("utf-8")
    sig_exp = compute_dodo_signature(raw_exp, settings.dodo_webhook_secret)
    res2 = client.post(
        "/api/webhooks/dodo",
        content=raw_exp,
        headers={"X-Dodo-Signature": sig_exp, "Content-Type": "application/json"},
    )
    assert res2.status_code == 200
    assert res2.json()["plan_status"] == "expired"
    assert res2.json()["billing_active"] is False

    with pytest.raises(BillingInactiveError):
        assert_billing_active(tenant)


def test_select_plan_endpoint() -> None:
    tenant = _make_tenant()
    client, _ = _make_client(tenant)
    res = client.post(
        f"/api/billing/tenants/{tenant.id}/select-plan",
        json={"provider": "razorpay", "plan_tier": "pro"},
    )
    assert res.status_code == 200
    assert res.json()["billing_provider"] == "razorpay"
    assert res.json()["plan_tier"] == "starter"
    assert res.json()["plan_status"] == "trial"


def test_catalog_prices_and_crawl_limits() -> None:
    from app.services.billing import CRAWL_PAGE_LIMITS, PLAN_CATALOG, TIER_REPLY_LIMITS

    assert TIER_REPLY_LIMITS == {"starter": 5000, "growth": 12000, "business": 30000}
    assert CRAWL_PAGE_LIMITS == {"starter": 50, "growth": 200, "business": 1000}
    assert [p["monthly_amount"] for p in PLAN_CATALOG["razorpay"]] == [2499, 4999, 9999]
    assert [p["monthly_amount"] for p in PLAN_CATALOG["dodo"]] == [49, 99, 199]


def test_price_hint_uses_catalog() -> None:
    from app.services.billing import price_hint

    assert "2,499" in price_hint("razorpay") and "9,999" in price_hint("razorpay")
    assert "$49" in price_hint("dodo") and "$199" in price_hint("dodo")
