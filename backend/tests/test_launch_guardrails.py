"""Tests for Pre-Launch Security, Billing, Abuse & Isolation Guardrails (P0-1 to P0-5)."""

from __future__ import annotations

import asyncio
import base64
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import BackgroundTasks, HTTPException
from fastapi.testclient import TestClient

from app.api import auth as auth_api
from app.api.catalog import CrawlStartRequest, start_website_crawl
from app.api.chat import TEST_CHAT_TRIAL_LIMIT, get_orchestrator_fn
from app.api.cron import expire_overdue_trials
from app.api.onboarding import _enforce_knowledge_guardrails
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import (
    Appointment,
    AutomationMode,
    Lead,
    LeadState,
    Message,
    MessageDirection,
    PlanStatus,
    Tenant,
)
from app.core.orchestrator import OrchestratorResult
from app.core.rate_limit import SlidingWindowRateLimiter, check_monthly_token_cap
from app.core.state_machine import BillingInactiveError, assert_billing_active
from app.main import create_app
from app.services.billing import crawl_page_limit_for, knowledge_chunk_limit_for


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


class _GuardrailDB:
    def __init__(
        self,
        tenants: list[Tenant] | None = None,
        leads: list[Lead] | None = None,
        messages: list[Message] | None = None,
        appointments: list[Appointment] | None = None,
        active_chunk_count: int = 0,
        sql_token_sum: int = 0,
    ) -> None:
        self.tenants = list(tenants or [])
        self.leads = list(leads or [])
        self.messages = list(messages or [])
        self.appointments = list(appointments or [])
        self.active_chunk_count = active_chunk_count
        self.sql_token_sum = sql_token_sum
        self.committed = False

    def add(self, obj: object) -> None:
        if isinstance(obj, Tenant):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.tenants.append(obj)
        elif isinstance(obj, Lead):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.leads.append(obj)
        elif isinstance(obj, Message):
            if obj.id is None:
                obj.id = uuid.uuid4()
            if obj.created_at is None:
                obj.created_at = datetime.now(UTC)
            self.messages.append(obj)
        elif isinstance(obj, Appointment):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.appointments.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True

    async def refresh(self, _obj: object) -> None:
        return None

    async def delete(self, obj: object) -> None:
        if isinstance(obj, Lead):
            self.leads = [l for l in self.leads if l.id != obj.id]
            self.messages = [m for m in self.messages if m.lead_id != obj.id]
            self.appointments = [a for a in self.appointments if a.lead_id != obj.id]

    async def rollback(self) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        params = stmt.compile().params

        if sql.startswith("DELETE FROM messages"):
            lid = next((v for k, v in params.items() if "lead_id" in k), None)
            self.messages = [m for m in self.messages if m.lead_id != lid]
            return _FakeResult([])

        if sql.startswith("DELETE FROM appointments"):
            lid = next((v for k, v in params.items() if "lead_id" in k), None)
            self.appointments = [a for a in self.appointments if a.lead_id != lid]
            return _FakeResult([])

        if "FROM tenants" in sql:
            email = next((v for k, v in params.items() if "owner_email" in k), None)
            if email is not None:
                return _FakeResult([t for t in self.tenants if t.owner_email == email])
            slug = next((v for k, v in params.items() if "public_slug" in k), None)
            if slug is not None:
                return _FakeResult([t for t in self.tenants if t.public_slug == slug])
            tid = next((v for k, v in params.items() if k.startswith("id")), None)
            if tid is not None:
                return _FakeResult([t for t in self.tenants if t.id == tid])
            return _FakeResult(list(self.tenants))

        if "count(" in sql.lower() and "FROM knowledge_chunks" in sql:
            return _FakeResult([self.active_chunk_count])

        if "sum(" in sql.lower() and "FROM messages" in sql:
            return _FakeResult([self.sql_token_sum])

        if "count(" in sql.lower() and "FROM messages" in sql:
            inbound_count = sum(
                1 for m in self.messages if m.direction == MessageDirection.INBOUND
            )
            return _FakeResult([inbound_count])

        if "FROM leads" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            phone = next((v for k, v in params.items() if "customer_phone" in k), None)
            return _FakeResult(
                [
                    l
                    for l in self.leads
                    if (tid is None or l.tenant_id == tid)
                    and (phone is None or l.customer_phone == phone)
                ]
            )

        if "FROM messages" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            lid = next((v for k, v in params.items() if "lead_id" in k), None)
            return _FakeResult(
                [
                    m
                    for m in self.messages
                    if (tid is None or m.tenant_id == tid)
                    and (lid is None or m.lead_id == lid)
                ]
            )

        if "FROM appointments" in sql:
            return _FakeResult([])

        return _FakeResult([])


def _make_tenant(
    *,
    plan_tier: str = "starter",
    plan_status: PlanStatus = PlanStatus.TRIAL,
    trial_ends_at: datetime | None = None,
    billing_subscription_id: str | None = None,
    is_suspended: bool = False,
) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name="SmileCare Clinic",
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Ananya",
        owner_email=f"owner-{uuid.uuid4().hex[:6]}@smilecare.in",
        owner_whatsapp_phone="+919820012345",
        public_slug=f"smilecare-{uuid.uuid4().hex[:6]}",
        automation_mode=AutomationMode.AUTOPILOT,
        plan_tier=plan_tier,
        plan_status=plan_status,
        trial_ends_at=trial_ends_at,
        billing_subscription_id=billing_subscription_id,
        is_suspended=is_suspended,
        monthly_token_cap=500000,
    )


def _make_client(
    db: _GuardrailDB,
    *,
    auth_required: bool = False,
    invite_code: str = "",
) -> TestClient:
    app = create_app()
    settings = Settings(
        auth_required=auth_required,
        secret_key="test-launch-guardrails-secret",
        invite_code=invite_code,
        rate_limit_ip_per_minute=100,
        rate_limit_tenant_per_minute=100,
    )

    async def _override_db():
        yield db

    async def _fake_orch(_db, *, tenant, lead, message_text, recent_history=None):
        return OrchestratorResult(
            status="replied",
            reply_text="Scaling is Rs. 1500.",
            lead_state=LeadState.QUALIFYING,
            source_agent="rag",
            critic_verdict="approved",
        )

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_orchestrator_fn] = lambda: _fake_orch
    return TestClient(app)


# ---------------------------------------------------------------------------
# P0-1: Auth & Billing Lockdown
# ---------------------------------------------------------------------------


def test_p0_1_chat_and_select_plan_require_auth_when_enabled() -> None:
    tenant = _make_tenant()
    db = _GuardrailDB(tenants=[tenant])
    client = _make_client(db, auth_required=True)

    r_hist = client.get(f"/api/chat/{tenant.id}/history", params={"customer_phone": "+919900011111"})
    r_msg = client.post(
        f"/api/chat/{tenant.id}/messages",
        json={"customer_phone": "+919900011111", "message": "Hello"},
    )
    r_plan = client.post(
        f"/api/billing/tenants/{tenant.id}/select-plan",
        json={"provider": "razorpay", "plan_tier": "business"},
    )
    assert r_hist.status_code == 401
    assert r_msg.status_code == 401
    assert r_plan.status_code == 401


@pytest.mark.parametrize("inactive_status", [PlanStatus.EXPIRED, PlanStatus.CANCELLED, PlanStatus.PAST_DUE])
def test_p0_1_select_plan_rejects_inactive_accounts(inactive_status: PlanStatus) -> None:
    tenant = _make_tenant(plan_status=inactive_status)
    db = _GuardrailDB(tenants=[tenant])
    client = _make_client(db, auth_required=False)

    res = client.post(
        f"/api/billing/tenants/{tenant.id}/select-plan",
        json={"provider": "razorpay", "plan_tier": "growth"},
    )
    assert res.status_code == 402


def test_p0_1_select_plan_blocks_trial_self_upgrade_and_preserves_trial_end() -> None:
    original_end = datetime.now(UTC) + timedelta(days=3)
    tenant = _make_tenant(plan_tier="starter", plan_status=PlanStatus.TRIAL, trial_ends_at=original_end)
    db = _GuardrailDB(tenants=[tenant])
    client = _make_client(db, auth_required=False)

    res = client.post(
        f"/api/billing/tenants/{tenant.id}/select-plan",
        json={"provider": "razorpay", "plan_tier": "business"},
    )
    assert res.status_code == 200
    assert res.json()["plan_tier"] == "starter"
    assert tenant.trial_ends_at == original_end


def test_p0_1_register_ignores_plan_tier_enforces_invite_and_rate_limits(monkeypatch) -> None:
    monkeypatch.setattr(auth_api, "rate_limiter", SlidingWindowRateLimiter())
    db = _GuardrailDB()
    client = _make_client(db, invite_code="PILOT-2026")

    base_payload = {
        "business_name": "Clinic One",
        "owner_name": "Dr. A",
        "owner_email": "one@clinic.in",
        "owner_whatsapp_phone": "+919820011111",
        "password": "password123",
        "plan_tier": "business",
    }

    bad_invite = client.post(
        "/api/auth/register",
        json=base_payload,
        headers={"X-Forwarded-For": "198.51.100.1"},
    )
    assert bad_invite.status_code == 403

    good = client.post(
        "/api/auth/register",
        json={**base_payload, "invite_code": "PILOT-2026"},
        headers={"X-Forwarded-For": "198.51.100.1"},
    )
    assert good.status_code == 201
    assert db.tenants[0].plan_tier == "starter"

    # Exhaust 5/hour IP rate limit (bad_invite already counted as attempt #1, good as #2)
    for i in range(3):
        r = client.post(
            "/api/auth/register",
            json={**base_payload, "owner_email": f"u{i}@clinic.in", "invite_code": "PILOT-2026"},
            headers={"X-Forwarded-For": "198.51.100.1"},
        )
        assert r.status_code == 201

    limited = client.post(
        "/api/auth/register",
        json={**base_payload, "owner_email": "u99@clinic.in", "invite_code": "PILOT-2026"},
        headers={"X-Forwarded-For": "198.51.100.1"},
    )
    assert limited.status_code == 429


# ---------------------------------------------------------------------------
# P0-2: Trial Expiration
# ---------------------------------------------------------------------------


def test_p0_2_assert_billing_active_checks_trial_ends_at() -> None:
    expired_trial = _make_tenant(
        plan_status=PlanStatus.TRIAL,
        trial_ends_at=datetime.now(UTC) - timedelta(hours=1),
    )
    with pytest.raises(BillingInactiveError):
        assert_billing_active(expired_trial)

    valid_trial = _make_tenant(
        plan_status=PlanStatus.TRIAL,
        trial_ends_at=datetime.now(UTC) + timedelta(days=5),
    )
    assert_billing_active(valid_trial)


def test_p0_2_expire_overdue_trials_only_flips_overdue() -> None:
    now = datetime.now(UTC)
    overdue = _make_tenant(plan_status=PlanStatus.TRIAL, trial_ends_at=now - timedelta(days=1))
    active_trial = _make_tenant(plan_status=PlanStatus.TRIAL, trial_ends_at=now + timedelta(days=2))

    mock_result = MagicMock()
    mock_result.scalars.return_value.all.return_value = [overdue]
    mock_db = AsyncMock()
    mock_db.execute.return_value = mock_result

    count = asyncio.run(expire_overdue_trials(mock_db, now_utc=now))
    assert count == 1
    assert overdue.plan_status == PlanStatus.EXPIRED
    assert active_trial.plan_status == PlanStatus.TRIAL
    mock_db.commit.assert_awaited_once()


# ---------------------------------------------------------------------------
# P0-3: Crawl & Knowledge Guardrails
# ---------------------------------------------------------------------------


def test_p0_3_crawl_page_limit_for_unpaid_trial_vs_paid() -> None:
    unpaid_trial = _make_tenant(plan_tier="business", plan_status=PlanStatus.TRIAL, billing_subscription_id=None)
    assert crawl_page_limit_for(unpaid_trial) == 10

    for tier, expected in [("starter", 50), ("growth", 200), ("business", 1000)]:
        paid = _make_tenant(plan_tier=tier, plan_status=PlanStatus.ACTIVE, billing_subscription_id="sub_123")
        assert crawl_page_limit_for(paid) == expected


def test_p0_3_start_website_crawl_blocks_suspended_and_expired_trial() -> None:
    suspended = _make_tenant(is_suspended=True, plan_status=PlanStatus.ACTIVE)
    r1 = MagicMock()
    r1.scalar_one_or_none.return_value = suspended
    db1 = AsyncMock()
    db1.execute.return_value = r1

    with pytest.raises(HTTPException) as exc1:
        asyncio.run(
            start_website_crawl(
                tenant_id=suspended.id,
                payload=CrawlStartRequest(url="https://example.com", permission_confirmed=True),
                background=BackgroundTasks(),
                db=db1,
                runner=AsyncMock(),
                _auth=None,
            )
        )
    assert exc1.value.status_code == 403

    expired = _make_tenant(
        plan_status=PlanStatus.TRIAL,
        trial_ends_at=datetime.now(UTC) - timedelta(days=1),
    )
    r2 = MagicMock()
    r2.scalar_one_or_none.return_value = expired
    db2 = AsyncMock()
    db2.execute.return_value = r2

    with pytest.raises(HTTPException) as exc2:
        asyncio.run(
            start_website_crawl(
                tenant_id=expired.id,
                payload=CrawlStartRequest(url="https://example.com", permission_confirmed=True),
                background=BackgroundTasks(),
                db=db2,
                runner=AsyncMock(),
                _auth=None,
            )
        )
    assert exc2.value.status_code == 402


def test_p0_3_knowledge_guardrails_and_upload_size_limit() -> None:
    suspended = _make_tenant(is_suspended=True, plan_status=PlanStatus.ACTIVE)
    with pytest.raises(HTTPException) as exc_susp:
        asyncio.run(_enforce_knowledge_guardrails(_GuardrailDB(), suspended))  # type: ignore[arg-type]
    assert exc_susp.value.status_code == 403

    expired = _make_tenant(
        plan_status=PlanStatus.TRIAL,
        trial_ends_at=datetime.now(UTC) - timedelta(hours=2),
    )
    with pytest.raises(HTTPException) as exc_exp:
        asyncio.run(_enforce_knowledge_guardrails(_GuardrailDB(), expired))  # type: ignore[arg-type]
    assert exc_exp.value.status_code == 402

    starter = _make_tenant(plan_tier="starter", plan_status=PlanStatus.ACTIVE)
    at_cap_db = _GuardrailDB(active_chunk_count=knowledge_chunk_limit_for(starter))
    with pytest.raises(HTTPException) as exc_cap:
        asyncio.run(_enforce_knowledge_guardrails(at_cap_db, starter))  # type: ignore[arg-type]
    assert exc_cap.value.status_code == 429

    # Upload > 5 MB returns 413
    db_upload = _GuardrailDB(tenants=[starter], active_chunk_count=0)
    client = _make_client(db_upload)
    oversized_b64 = base64.b64encode(b"x" * (5 * 1024 * 1024 + 10)).decode("ascii")
    res = client.post(
        f"/api/onboarding/tenants/{starter.id}/knowledge/upload",
        json={
            "filename": "huge.pdf",
            "mime_type": "application/pdf",
            "content_base64": oversized_b64,
        },
    )
    assert res.status_code == 413


# ---------------------------------------------------------------------------
# P0-4: Test Chat Quota & Isolation
# ---------------------------------------------------------------------------


def test_p0_4_test_chat_marks_is_test_enforces_quota_and_resets() -> None:
    tenant = _make_tenant(plan_status=PlanStatus.TRIAL)
    db = _GuardrailDB(tenants=[tenant])
    client = _make_client(db)

    res = client.post(
        f"/api/chat/{tenant.id}/messages",
        json={"customer_phone": "+919800100001", "message": "Scaling price?"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["test_messages_limit"] == TEST_CHAT_TRIAL_LIMIT
    assert body["test_messages_used"] == 1
    assert db.leads[0].is_test is True

    # Reset history archives the test thread while preserving messages for quota metering
    lead_id = db.leads[0].id
    del_res = client.delete(
        f"/api/chat/{tenant.id}/history",
        params={"customer_phone": "+919800100001"},
    )
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True
    assert db.leads[0].customer_phone == f"archived_test:{lead_id}"
    assert len(db.messages) == 1

    # Simulate hitting the 30-message trial cap
    for _ in range(TEST_CHAT_TRIAL_LIMIT):
        db.messages.append(
            Message(
                id=uuid.uuid4(),
                tenant_id=tenant.id,
                lead_id=lead_id,
                direction=MessageDirection.INBOUND,
                content="hi",
                created_at=datetime.now(UTC),
            )
        )
    capped = client.post(
        f"/api/chat/{tenant.id}/messages",
        json={"customer_phone": "+919800100001", "message": "One more"},
    )
    assert capped.status_code == 429


# ---------------------------------------------------------------------------
# P0-5: SQL Monthly Token Cap
# ---------------------------------------------------------------------------


def test_p0_5_check_monthly_token_cap_uses_sql_sum() -> None:
    tenant = SimpleNamespace(id=uuid.uuid4(), monthly_token_cap=1000)

    db_under = _GuardrailDB(sql_token_sum=800)
    ok_under, used_under, cap_under = asyncio.run(
        check_monthly_token_cap(db_under, tenant=tenant)  # type: ignore[arg-type]
    )
    assert (ok_under, used_under, cap_under) == (True, 800, 1000)

    db_over = _GuardrailDB(sql_token_sum=1000)
    ok_over, used_over, cap_over = asyncio.run(
        check_monthly_token_cap(db_over, tenant=tenant)  # type: ignore[arg-type]
    )
    assert (ok_over, used_over, cap_over) == (False, 1000, 1000)


# ---------------------------------------------------------------------------
# Admin Portal: USD + INR & Business-Specific Costing
# ---------------------------------------------------------------------------


def test_admin_costs_returns_inr_tenant_labels_and_tenant_filter() -> None:
    from decimal import Decimal

    from app.api.admin_console import get_costs, get_tenant_detail, list_tenants

    t1 = _make_tenant(plan_tier="starter", plan_status=PlanStatus.ACTIVE)
    t1.business_name = "Glow Dental"

    # 1) group_by="tenant" resolves business_name label and computes cost_inr
    r_costs = MagicMock()
    r_costs.all.return_value = [(str(t1.id), Decimal("1.500000"), 12, 1, 3000, 1200)]
    r_names = MagicMock()
    r_names.all.return_value = [(t1.id, "Glow Dental")]

    db_tenant_group = AsyncMock()
    db_tenant_group.execute.side_effect = [r_costs, r_names]

    rows = asyncio.run(get_costs(group_by="tenant", tenant_id=None, db=db_tenant_group, _admin=None))
    assert len(rows) == 1
    assert rows[0].key == str(t1.id)
    assert rows[0].label == "Glow Dental"
    assert rows[0].cost_usd == 1.5
    assert rows[0].cost_inr == 126.0

    # 2) tenant_id filter passes tenant_id into WHERE clause
    r_filtered = MagicMock()
    r_filtered.all.return_value = [("gemini-2.5-flash", Decimal("0.500000"), 5, 0, 1000, 500)]
    db_filtered = AsyncMock()
    db_filtered.execute.return_value = r_filtered

    filtered_rows = asyncio.run(
        get_costs(group_by="model", tenant_id=t1.id, db=db_filtered, _admin=None)
    )
    assert len(filtered_rows) == 1
    assert filtered_rows[0].cost_inr == 42.0
    compiled_sql = str(db_filtered.execute.call_args.args[0])
    assert "usage_events.tenant_id" in compiled_sql

    # 3) list_tenants and get_tenant_detail include month_cost_inr, mrr_inr, margin_inr
    r_list = MagicMock()
    r_list.all.return_value = [(t1, Decimal("1.0"), 4200, datetime.now(UTC))]
    db_list = AsyncMock()
    db_list.execute.return_value = r_list

    summaries = asyncio.run(list_tenants(limit=100, db=db_list, _admin=None))
    assert len(summaries) == 1
    assert summaries[0].month_cost_usd == 1.0
    assert summaries[0].month_cost_inr == 84.0
    assert summaries[0].mrr_inr == 2499.0
    assert summaries[0].margin_inr == 2415.0

    db_detail = AsyncMock()
    db_detail.get.return_value = t1
    r_usage = MagicMock()
    r_usage.one.return_value = (Decimal("1.0"), 4200)
    r_states = MagicMock()
    r_states.all.return_value = []
    r_appts = MagicMock()
    r_appts.scalar_one.return_value = 0
    r_chunks = MagicMock()
    r_chunks.scalar_one.return_value = 0
    r_last = MagicMock()
    r_last.scalar_one.return_value = None
    db_detail.execute.side_effect = [r_usage, r_states, r_appts, r_chunks, r_last]

    detail = asyncio.run(get_tenant_detail(tenant_id=t1.id, db=db_detail, _admin=None))
    assert detail.month_cost_inr == 84.0
    assert detail.mrr_inr == 2499.0
    assert detail.margin_inr == 2415.0

