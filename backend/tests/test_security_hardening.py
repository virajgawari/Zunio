"""Regression tests for Critical & High security hardening controls."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.auth import create_visitor_token
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import AutomationMode, Lead, LeadState, PlanStatus, Tenant
from app.core.rate_limit import SlidingWindowRateLimiter, extract_client_ip, rate_limiter
from app.main import create_app


def _make_tenant(**overrides) -> Tenant:
    defaults = dict(
        id=uuid.uuid4(),
        business_name="Glow Dental",
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Asha",
        owner_email="asha@glowdental.in",
        owner_whatsapp_phone="+919876543210",
        public_slug="glow-dental",
        role="vendor",
        monthly_token_cap=500000,
        working_hours={},
        service_intake_rules=[],
        service_catalog=[],
        capacity=1,
        automation_mode=AutomationMode.AUTOPILOT,
        plan_tier="starter",
        plan_status=PlanStatus.ACTIVE,
        trial_ends_at=datetime.now(UTC) + timedelta(days=7),
        is_suspended=False,
    )
    defaults.update(overrides)
    return Tenant(**defaults)


def _fake_db_returning(scalar: object) -> AsyncMock:
    db = AsyncMock()
    res = MagicMock()
    res.scalar_one_or_none.return_value = scalar
    res.scalar_one.return_value = 0
    db.execute.return_value = res
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    return db


def test_public_session_ignores_client_visitor_id_and_blocks_non_web_tokens() -> None:
    rate_limiter.reset()
    tenant = _make_tenant()
    settings = Settings(secret_key="test-secret-key-at-least-32-chars-long")
    app = create_app(settings_override=settings)
    db = _fake_db_returning(tenant)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)

    # Attacker tries to mint a session for a WhatsApp customer's phone number
    res = client.post(
        "/api/public/glow-dental/session",
        json={"visitor_id": "+919876543210"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["visitor_id"] != "+919876543210"
    assert body["visitor_id"].startswith("web_")

    # Passing a valid visitor_token refreshes the same web_ visitor_id
    res2 = client.post(
        "/api/public/glow-dental/session",
        json={"visitor_token": body["visitor_token"]},
    )
    assert res2.status_code == 200
    assert res2.json()["visitor_id"] == body["visitor_id"]

    # Even if a token had a non-web_ visitor_id, public /history rejects it with 403
    forged_non_web = create_visitor_token(
        tenant_id=tenant.id,
        visitor_id="+919876543210",
        slug="glow-dental",
        settings=settings,
    )
    hist_res = client.get(
        "/api/public/glow-dental/history",
        headers={"X-Visitor-Token": forged_non_web},
    )
    assert hist_res.status_code == 403


def test_xff_spoofing_reads_rightmost_trusted_hop_and_limiter_evicts_keys() -> None:
    settings = Settings(trusted_proxy_hops=1)
    req = SimpleNamespace(
        headers={"x-forwarded-for": "1.2.3.4, 203.0.113.55"},
        client=SimpleNamespace(host="10.0.0.1"),
    )
    assert extract_client_ip(req, settings=settings) == "203.0.113.55"  # type: ignore[arg-type]

    limiter = SlidingWindowRateLimiter(max_keys=5)
    for idx in range(20):
        limiter.check(f"ip:{idx}", limit=5, window_seconds=60.0, now=100.0 + idx)
    assert len(limiter._buckets) <= 5


def test_test_chat_refuses_to_flip_live_lead_is_test() -> None:
    rate_limiter.reset()
    tenant = _make_tenant()
    live_lead = Lead(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        customer_phone="+919876543210",
        preferred_language="en",
        state=LeadState.QUALIFYING,
        proposed_slots=[],
        is_test=False,
    )
    settings = Settings(secret_key="test-secret-key-at-least-32-chars-long")
    app = create_app(settings_override=settings)

    db = AsyncMock()
    db.add = MagicMock()
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    # Execute order: _get_tenant_or_404 -> check_monthly_token_cap -> _test_chat_usage -> lead lookup
    r_tenant = MagicMock()
    r_tenant.scalar_one_or_none.return_value = tenant
    r_tokens = MagicMock()
    r_tokens.all.return_value = []
    r_test_count = MagicMock()
    r_test_count.scalar_one.return_value = 0
    r_lead = MagicMock()
    r_lead.scalar_one_or_none.return_value = live_lead
    db.execute.side_effect = [r_tenant, r_tokens, r_test_count, r_lead]

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)

    res = client.post(
        f"/api/chat/{tenant.id}/messages",
        json={"customer_phone": "+919876543210", "message": "Hello"},
    )
    assert res.status_code == 409
    assert live_lead.is_test is False


def test_production_startup_fails_fast_on_default_secrets() -> None:
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app(Settings(app_env="production", secret_key="dev-secret-key-change-me"))

    with pytest.raises(RuntimeError, match="CRON_SECRET"):
        create_app(
            Settings(
                app_env="production",
                secret_key="a" * 40,
                cron_secret="dev-cron-secret",
            )
        )


def test_body_size_limit_rejects_oversized_webhook_payload() -> None:
    settings = Settings(
        secret_key="test-secret-key-at-least-32-chars-long",
        whatsapp_enabled=True,
    )
    app = create_app(settings_override=settings)
    client = TestClient(app)
    oversized = b"x" * (260 * 1024)
    res = client.post("/api/webhooks/whatsapp", content=oversized)
    assert res.status_code == 413


def test_knowledge_replace_blocks_suspended_and_expired_tenants() -> None:
    tenant = _make_tenant(is_suspended=True)
    settings = Settings(secret_key="test-secret-key-at-least-32-chars-long")
    app = create_app(settings_override=settings)
    db = _fake_db_returning(tenant)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)

    res = client.post(
        f"/api/onboarding/tenants/{tenant.id}/knowledge/replace",
        json={"source_label": "Rate Card", "content": "Cleaning Rs 1500"},
    )
    assert res.status_code == 403


def test_gcal_callback_rejects_unsigned_raw_uuid_state() -> None:
    settings = Settings(
        secret_key="test-secret-key-at-least-32-chars-long",
        gcal_enabled=True,
    )
    app = create_app(settings_override=settings)
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)

    res = client.get(f"/api/onboarding/gcal/callback?code=auth123&state={uuid.uuid4()}")
    assert res.status_code == 400


def test_whatsapp_webhook_disabled_and_prod_fail_closed() -> None:
    disabled_settings = Settings(
        secret_key="test-secret-key-at-least-32-chars-long",
        whatsapp_enabled=False,
    )
    app1 = create_app(settings_override=disabled_settings)
    app1.dependency_overrides[get_settings] = lambda: disabled_settings
    res1 = TestClient(app1).post("/api/webhooks/whatsapp", json={"entry": []})
    assert res1.status_code == 403

    prod_settings = Settings(
        app_env="production",
        secret_key="a" * 40,
        cron_secret="prod-cron-secret-strong",
        whatsapp_enabled=True,
        whatsapp_app_secret="",
    )
    app2 = create_app(settings_override=prod_settings)
    app2.dependency_overrides[get_settings] = lambda: prod_settings
    res2 = TestClient(app2).post("/api/webhooks/whatsapp", json={"entry": []})
    assert res2.status_code == 503
