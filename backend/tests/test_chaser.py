"""Tests for Task 3.2: Agent 4 (Autonomous Chaser Cron)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.agents.chaser_agent import (
    apply_chaser_step,
    evaluate_chaser_eligibility,
    is_in_quiet_hours,
    run_chaser_agent,
)
from app.agents.schemas import ChaserInput, ChaserOutput
from app.api.cron import run_chaser_batch
from app.core.config import Settings, get_settings
from app.core.models import AutomationMode, Lead, LeadState, Message, PlanStatus, Tenant
from app.main import create_app
from app.services.llm_client import LLMResult


class _FakeLLMClient:
    async def generate_structured(self, *, tier, system_prompt, user_prompt, response_schema, temperature=0.0):
        assert tier == "fast"
        return LLMResult(
            data=ChaserOutput(
                followup_message="Just checking in — would you still like to book Teeth Scaling?",
                next_state="QUALIFYING",
            ),
            provider="mock",
            model="mock-fast",
            token_usage={"total_tokens": 20},
        )


class _FakeWhatsAppClient:
    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []

    async def send_text_message(self, *, phone_number_id, access_token, to_phone, body) -> str:
        self.sent.append({"to_phone": to_phone, "body": body})
        return f"wamid.chaser.{len(self.sent)}"


class _FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return list(self._rows)

    def scalar_one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None

    def scalar_one(self) -> Any:
        return self._rows[0]


class _FakeCronDB:
    def __init__(self, pairs: list[tuple[Lead, Tenant]], used: int = 0) -> None:
        self.pairs = pairs
        self.used = used
        self.added: list[object] = []
        self.committed = False

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def commit(self) -> None:
        self.committed = True

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        if "count(" in sql.lower():
            return _FakeResult([self.used])
        if "FROM messages" in sql:
            return _FakeResult(["We have 10 AM and 11 AM available tomorrow."])
        return _FakeResult(self.pairs)


def _make_tenant(*, plan_status: PlanStatus = PlanStatus.ACTIVE) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name="Glow Dental Clinic",
        owner_name="Dr. Mehta",
        owner_email="mehta@glowdental.in",
        owner_whatsapp_phone="+919820000001",
        whatsapp_phone_id="phone_123",
        whatsapp_access_token="token_abc",
        timezone="Asia/Kolkata",
        automation_mode=AutomationMode.AUTOPILOT,
        plan_status=plan_status,
    )


def _make_lead(
    tenant_id: uuid.UUID,
    *,
    state: LeadState = LeadState.QUALIFYING,
    chaser_step: int = 0,
    last_outbound_msg_at: datetime | None = None,
) -> Lead:
    return Lead(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        customer_phone="+919820012345",
        preferred_language="en",
        interested_service="Teeth Scaling",
        state=state,
        chaser_step=chaser_step,
        last_outbound_msg_at=last_outbound_msg_at,
    )


def test_quiet_hours_blocks_night_and_early_morning() -> None:
    ist = ZoneInfo("Asia/Kolkata")
    assert is_in_quiet_hours("Asia/Kolkata", datetime(2026, 11, 27, 22, 0, tzinfo=ist).astimezone(timezone.utc)) is True
    assert is_in_quiet_hours("Asia/Kolkata", datetime(2026, 11, 27, 7, 30, tzinfo=ist).astimezone(timezone.utc)) is True
    assert is_in_quiet_hours("Asia/Kolkata", datetime(2026, 11, 27, 11, 0, tzinfo=ist).astimezone(timezone.utc)) is False


def test_cadence_2h_24h_72h_and_skips_booked_escalated_cold() -> None:
    tenant = _make_tenant()
    ist = ZoneInfo("Asia/Kolkata")
    now = datetime(2026, 11, 27, 14, 0, tzinfo=ist).astimezone(timezone.utc)

    # Not yet 2h -> None
    lead_1h = _make_lead(tenant.id, chaser_step=0, last_outbound_msg_at=now - timedelta(hours=1))
    assert evaluate_chaser_eligibility(tenant, lead_1h, now_utc=now) is None

    # >= 2h -> step 1
    lead_2h = _make_lead(tenant.id, chaser_step=0, last_outbound_msg_at=now - timedelta(hours=2, minutes=5))
    assert evaluate_chaser_eligibility(tenant, lead_2h, now_utc=now) == 1

    # >= 24h -> step 2
    lead_24h = _make_lead(tenant.id, chaser_step=1, last_outbound_msg_at=now - timedelta(hours=25))
    assert evaluate_chaser_eligibility(tenant, lead_24h, now_utc=now) == 2

    # >= 72h -> step 3
    lead_72h = _make_lead(tenant.id, chaser_step=2, last_outbound_msg_at=now - timedelta(hours=73))
    assert evaluate_chaser_eligibility(tenant, lead_72h, now_utc=now) == 3

    # Never chase BOOKED, ESCALATED, or COLD
    for blocked_state in (LeadState.BOOKED, LeadState.ESCALATED, LeadState.COLD):
        blocked = _make_lead(tenant.id, state=blocked_state, chaser_step=0, last_outbound_msg_at=now - timedelta(hours=10))
        assert evaluate_chaser_eligibility(tenant, blocked, now_utc=now) is None


@pytest.mark.asyncio
async def test_chaser_step_3_transitions_lead_to_cold() -> None:
    tenant = _make_tenant()
    ist = ZoneInfo("Asia/Kolkata")
    now = datetime(2026, 11, 27, 15, 0, tzinfo=ist).astimezone(timezone.utc)
    lead = _make_lead(
        tenant.id,
        state=LeadState.SLOT_PROPOSED,
        chaser_step=2,
        last_outbound_msg_at=now - timedelta(hours=74),
    )

    res = await run_chaser_agent(
        ChaserInput(
            tenant_id=tenant.id,
            lead_id=lead.id,
            business_name=tenant.business_name,
            detected_language="en",
            chaser_step=3,
            interested_service="Teeth Scaling",
            last_assistant_message="We have 10 AM open.",
        ),
        current_state=lead.state,
        llm_client=_FakeLLMClient(),  # type: ignore[arg-type]
    )
    assert res.data.next_state == "COLD"

    apply_chaser_step(lead, next_step=3, now_utc=now)
    assert lead.chaser_step == 3
    assert lead.state == LeadState.COLD


@pytest.mark.asyncio
async def test_run_chaser_batch_sends_eligible_and_skips_quiet_or_ineligible() -> None:
    tenant = _make_tenant()
    ist = ZoneInfo("Asia/Kolkata")
    now = datetime(2026, 11, 27, 15, 0, tzinfo=ist).astimezone(timezone.utc)

    eligible_lead = _make_lead(tenant.id, chaser_step=0, last_outbound_msg_at=now - timedelta(hours=3))
    too_soon_lead = _make_lead(tenant.id, chaser_step=0, last_outbound_msg_at=now - timedelta(minutes=30))
    db = _FakeCronDB([(eligible_lead, tenant), (too_soon_lead, tenant)])
    wa = _FakeWhatsAppClient()

    summary = await run_chaser_batch(
        db,  # type: ignore[arg-type]
        now_utc=now,
        llm_client=_FakeLLMClient(),  # type: ignore[arg-type]
        wa_client=wa,  # type: ignore[arg-type]
    )

    assert summary["sent"] == 1
    assert summary["skipped"] == 1
    assert eligible_lead.chaser_step == 1
    assert len(wa.sent) == 1
    assert db.committed is True
    assert any(isinstance(x, Message) and x.agent_name == "4_chaser" for x in db.added)


async def _run_with_used(plan_tier: str, used: int) -> tuple[dict[str, Any], Lead]:
    tenant = _make_tenant()
    tenant.plan_tier = plan_tier
    now = datetime(2026, 11, 27, 9, 30, tzinfo=timezone.utc)
    lead = _make_lead(tenant.id, chaser_step=0, last_outbound_msg_at=now - timedelta(hours=3))
    db = _FakeCronDB([(lead, tenant)], used=used)
    summary = await run_chaser_batch(
        db,  # type: ignore[arg-type]
        now_utc=now,
        llm_client=_FakeLLMClient(),  # type: ignore[arg-type]
        wa_client=_FakeWhatsAppClient(),  # type: ignore[arg-type]
    )
    return summary, lead


@pytest.mark.asyncio
async def test_starter_follow_up_limit_blocks_and_keeps_lead_queued() -> None:
    summary, lead = await _run_with_used("starter", 50)
    assert summary["sent"] == 0
    assert summary["limit_reached"] == 1
    assert lead.chaser_step == 0


@pytest.mark.asyncio
async def test_starter_under_limit_sends() -> None:
    summary, lead = await _run_with_used("starter", 49)
    assert summary["sent"] == 1
    assert lead.chaser_step == 1


@pytest.mark.asyncio
async def test_pro_is_unlimited() -> None:
    summary, _ = await _run_with_used("pro", 10_000)
    assert summary["sent"] == 1
    assert summary["limit_reached"] == 0


def test_cron_endpoint_requires_valid_secret() -> None:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(cron_secret="top-secret-cron")
    client = TestClient(app)

    unauth = client.post("/api/cron/run-chaser", headers={"X-Cron-Secret": "wrong"})
    assert unauth.status_code == 401
