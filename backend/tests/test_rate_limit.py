"""Tests for Task 5.1: Per-IP/Per-Tenant Rate Limiting & Monthly LLM Token Cap."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient

from app.api.chat import get_orchestrator_fn, get_rate_limiter
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import (
    AutomationMode,
    Lead,
    LeadState,
    Message,
    MessageDirection,
    PlanStatus,
    Tenant,
)
from app.core.orchestrator import OrchestratorResult
from app.core.rate_limit import SlidingWindowRateLimiter, _extract_message_tokens
from app.main import create_app


class _FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalar_one_or_none(self) -> Any:
        return self._items[0] if self._items else None

    def scalar_one(self) -> Any:
        return self._items[0]

    def scalars(self) -> _FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._items)


class _RateLimitDB:
    def __init__(self, tenant: Tenant, messages: list[Message] | None = None) -> None:
        self.tenant = tenant
        self.leads: list[Lead] = []
        self.messages: list[Message] = list(messages or [])

    def add(self, obj: object) -> None:
        if isinstance(obj, Lead):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.leads.append(obj)
        elif isinstance(obj, Message):
            if obj.id is None:
                obj.id = uuid.uuid4()
            if obj.created_at is None:
                obj.created_at = datetime.now(UTC)
            self.messages.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        if "FROM tenants" in sql:
            return _FakeResult([self.tenant])
        if "FROM leads" in sql:
            return _FakeResult(self.leads[:1])
        if "sum(" in sql.lower() and "FROM messages" in sql:
            return _FakeResult([sum(_extract_message_tokens(m.token_usage) for m in self.messages)])
        if "count(" in sql.lower() and "FROM messages" in sql:
            return _FakeResult(
                [sum(1 for m in self.messages if m.direction == MessageDirection.INBOUND)]
            )
        if "FROM messages" in sql:
            return _FakeResult(self.messages)
        return _FakeResult([])


def test_sliding_window_rate_limiter_enforces_and_expires() -> None:
    limiter = SlidingWindowRateLimiter()
    t0 = 1000.0

    ok1, _ = limiter.check("ip:1.2.3.4", limit=2, window_seconds=60.0, now=t0)
    ok2, _ = limiter.check("ip:1.2.3.4", limit=2, window_seconds=60.0, now=t0 + 10)
    ok3, retry = limiter.check("ip:1.2.3.4", limit=2, window_seconds=60.0, now=t0 + 20)
    assert ok1 is True
    assert ok2 is True
    assert ok3 is False
    assert retry >= 40

    # After window expires, requests are allowed again
    ok4, _ = limiter.check("ip:1.2.3.4", limit=2, window_seconds=60.0, now=t0 + 61)
    assert ok4 is True


def test_chat_endpoint_enforces_per_ip_rate_limit() -> None:
    tenant = Tenant(
        id=uuid.uuid4(),
        business_name="SmileCare Dental",
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Ananya",
        owner_email="ananya@smilecare.in",
        owner_whatsapp_phone="+919820012345",
        public_slug="smilecare-dental",
        monthly_token_cap=500000,
        automation_mode=AutomationMode.AUTOPILOT,
        plan_status=PlanStatus.TRIAL,
    )
    db = _RateLimitDB(tenant)
    limiter = SlidingWindowRateLimiter()
    settings = Settings(rate_limit_ip_per_minute=2, rate_limit_tenant_per_minute=100)

    async def _fake_orch(_db, *, tenant, lead, message_text, recent_history=None):
        return OrchestratorResult(
            status="replied",
            reply_text="Scaling is Rs. 1500.",
            lead_state=LeadState.QUALIFYING,
            source_agent="rag",
            critic_verdict="approved",
        )

    app = create_app()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_orchestrator_fn] = lambda: _fake_orch
    client = TestClient(app)

    payload = {"customer_phone": "+919900011111", "message": "Hi, scaling price?"}
    headers = {"X-Forwarded-For": "203.0.113.10"}

    assert client.post(f"/api/chat/{tenant.id}/messages", json=payload, headers=headers).status_code == 200
    assert client.post(f"/api/chat/{tenant.id}/messages", json=payload, headers=headers).status_code == 200
    blocked = client.post(f"/api/chat/{tenant.id}/messages", json=payload, headers=headers)
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers


def test_chat_endpoint_enforces_monthly_token_cap() -> None:
    tenant = Tenant(
        id=uuid.uuid4(),
        business_name="Budget Clinic",
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Raj",
        owner_email="raj@budget.in",
        owner_whatsapp_phone="+919820022222",
        public_slug="budget-clinic",
        monthly_token_cap=1000,
        automation_mode=AutomationMode.AUTOPILOT,
        plan_status=PlanStatus.TRIAL,
    )
    existing_msg = Message(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        lead_id=uuid.uuid4(),
        direction=MessageDirection.OUTBOUND,
        content="Previous reply",
        token_usage={"total_tokens": 1200},
        created_at=datetime.now(UTC),
    )
    db = _RateLimitDB(tenant, messages=[existing_msg])
    limiter = SlidingWindowRateLimiter()
    settings = Settings(rate_limit_ip_per_minute=100, rate_limit_tenant_per_minute=100)

    app = create_app()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    client = TestClient(app)

    res = client.post(
        f"/api/chat/{tenant.id}/messages",
        json={"customer_phone": "+919900099999", "message": "Hello"},
    )
    assert res.status_code == 429
    assert "Monthly AI token cap reached" in res.json()["detail"]
