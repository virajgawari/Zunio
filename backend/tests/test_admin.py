"""Tests for Task 4.4: Founder Internal Admin Table API."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient

from app.core.db import get_db
from app.core.models import (
    AutomationMode,
    Message,
    MessageDirection,
    PlanStatus,
    Tenant,
)
from app.main import create_app


class _FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalars(self) -> _FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._items)


class _AdminDB:
    def __init__(self, tenants: list[Tenant], messages: list[Message]) -> None:
        self.tenants = tenants
        self.messages = messages

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        if "FROM tenants" in sql:
            return _FakeResult(self.tenants)
        if "FROM messages" in sql:
            return _FakeResult(self.messages)
        return _FakeResult([])


def test_admin_overview_aggregates_mrr_conversations_and_tokens() -> None:
    now = datetime.now(UTC)
    t_india = Tenant(
        id=uuid.uuid4(),
        business_name="SmileCare Dental",
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Ananya",
        owner_email="ananya@smilecare.in",
        owner_whatsapp_phone="+919820012345",
        automation_mode=AutomationMode.AUTOPILOT,
        billing_provider="razorpay",
        plan_tier="pro",
        plan_status=PlanStatus.ACTIVE,
        whatsapp_phone_id="phone-1",
        whatsapp_access_token="enc-tok",
        gcal_access_token="enc-gcal",
        created_at=now,
    )
    t_global = Tenant(
        id=uuid.uuid4(),
        business_name="London Physio Studio",
        business_category="clinic",
        timezone="Europe/London",
        owner_name="Dr. Liam",
        owner_email="liam@physio.uk",
        owner_whatsapp_phone="+447700900123",
        automation_mode=AutomationMode.DRAFT,
        billing_provider="dodo",
        plan_tier="starter",
        plan_status=PlanStatus.ACTIVE,
        created_at=now,
    )
    t_trial = Tenant(
        id=uuid.uuid4(),
        business_name="Glow Salon",
        business_category="salon",
        timezone="Asia/Kolkata",
        owner_name="Riya",
        owner_email="riya@glow.in",
        owner_whatsapp_phone="+919820011111",
        automation_mode=AutomationMode.DRAFT,
        plan_tier="starter",
        plan_status=PlanStatus.TRIAL,
        created_at=now,
    )

    lead_a = uuid.uuid4()
    lead_b = uuid.uuid4()
    messages = [
        Message(
            id=uuid.uuid4(),
            tenant_id=t_india.id,
            lead_id=lead_a,
            direction=MessageDirection.OUTBOUND,
            content="Scaling is Rs. 1500.",
            token_usage={"total_tokens": 1200},
            created_at=now,
        ),
        Message(
            id=uuid.uuid4(),
            tenant_id=t_india.id,
            lead_id=lead_b,
            direction=MessageDirection.OUTBOUND,
            content="Slot booked.",
            token_usage={"input_tokens": 500, "output_tokens": 300},
            created_at=now,
        ),
    ]

    db = _AdminDB([t_india, t_global, t_trial], messages)
    app = create_app()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    res = client.get("/api/admin/overview")
    assert res.status_code == 200
    body = res.json()
    assert body["total_tenants"] == 3
    assert body["active_tenants"] == 2
    assert body["trial_tenants"] == 1
    assert body["total_monthly_conversations"] == 2
    assert body["total_monthly_tokens"] == 2000
    # Razorpay Growth (2499 INR) + Dodo Starter (19 USD * 84 = 1596 INR) = 4095 INR
    assert body["total_mrr_inr"] == 4095.0
    assert body["total_mrr_usd"] > 40.0


def test_internal_render_console_requires_secret_and_hides_prod_docs() -> None:
    import base64

    from app.core.config import Settings, get_settings

    settings = Settings(
        app_env="production",
        auth_required=True,
        founder_admin_secret="render-console-secret",
        database_url="",
    )
    db = _AdminDB([], [])
    app = create_app(settings_override=settings)

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)

    # Production disables public Swagger /docs and hides internal LLM fallback order from /health
    assert client.get("/docs").status_code == 404
    health = client.get("/health").json()
    assert health["status"] == "ok"
    assert "llm_fallback_order" not in health

    # /internal/admin rejects unauthenticated access with Basic Auth challenge
    unauth = client.get("/internal/admin")
    assert unauth.status_code == 401
    assert "Basic" in unauth.headers.get("www-authenticate", "")

    # Valid Basic Auth renders the backend-only HTML Founder Console
    creds = base64.b64encode(b"founder:render-console-secret").decode("ascii")
    ok = client.get("/internal/admin", headers={"Authorization": f"Basic {creds}"})
    assert ok.status_code == 200
    assert "ZeroLeak Internal Founder Console" in ok.text
