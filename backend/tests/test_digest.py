"""Tests for Task 3.3: Agent 6 (9 PM Daily Digest & Owner Command Parser)."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest

from app.agents.digest_agent import (
    DailyDigestMetrics,
    execute_owner_command,
    format_daily_digest,
    parse_owner_command,
)
from app.agents.schemas import OwnerCommandOutput
from app.core.models import Lead, LeadState, PlanStatus, Tenant
from app.services.gcal import GoogleCalendarService
from app.services.llm_client import LLMResult


class _FakeLLMClient:
    def __init__(self, output: OwnerCommandOutput) -> None:
        self._output = output

    async def generate_structured(self, *, tier, system_prompt, user_prompt, response_schema, temperature=0.0):
        assert tier == "reasoning"
        return LLMResult(data=self._output, provider="mock", model="mock-reasoning", token_usage={"total_tokens": 30})


class _FakeResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value


class _FakeDB:
    def __init__(self, lead: Lead | None = None) -> None:
        self.lead = lead
        self.flushed = False

    async def execute(self, _stmt: Any) -> _FakeResult:
        return _FakeResult(self.lead)

    async def flush(self) -> None:
        self.flushed = True


def _make_tenant() -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name="Glow Dental Clinic",
        owner_name="Dr. Mehta",
        owner_email="mehta@glowdental.in",
        owner_whatsapp_phone="+919820000001",
        timezone="Asia/Kolkata",
        gcal_calendar_id="primary",
        gcal_access_token="ya29.owner-token",
        plan_status=PlanStatus.ACTIVE,
    )


def test_format_daily_digest_produces_strict_5_line_summary() -> None:
    digest = format_daily_digest(
        DailyDigestMetrics(
            business_name="Glow Dental Clinic",
            date_label="26 Nov 2026",
            leads_handled=18,
            appointments_booked=6,
            escalations=2,
            estimated_revenue_saved=9500.0,
            currency="INR",
        )
    )
    lines = digest.splitlines()
    assert len(lines) == 5
    assert "Glow Dental Clinic" in lines[0]
    assert "18" in lines[1]
    assert "6" in lines[2]
    assert "2" in lines[3]
    assert "₹9,500" in lines[4]


@pytest.mark.asyncio
async def test_parse_and_execute_block_calendar_owner_command() -> None:
    tenant = _make_tenant()
    parsed_cmd = OwnerCommandOutput(
        command_type="block_calendar",
        start_iso="2026-11-27T14:00:00+05:30",
        end_iso="2026-11-27T17:00:00+05:30",
        note_content="Clinic closed tomorrow 2 PM to 5 PM.",
        owner_confirmation_reply="Blocked tomorrow 2:00 PM – 5:00 PM on Google Calendar and updated clinic notice.",
    )

    llm_res = await parse_owner_command(
        tenant=tenant,
        command_text="Clinic closed tomorrow 2-5 PM",
        llm_client=_FakeLLMClient(parsed_cmd),  # type: ignore[arg-type]
    )
    assert llm_res.data.command_type == "block_calendar"

    created_events: list[dict[str, Any]] = []

    def gcal_handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/calendar/v3/calendars/primary/events"
        body = json.loads(request.content.decode("utf-8"))
        created_events.append(body)
        return httpx.Response(200, json={"id": "evt_block_2_5pm"})

    ingested_notes: list[str] = []

    async def fake_ingest(_db, *, tenant_id, text, source_type, source_label):
        assert tenant_id == tenant.id
        assert source_type == "owner_command"
        ingested_notes.append(text)
        return ["chunk_1"]

    async with httpx.AsyncClient(transport=httpx.MockTransport(gcal_handler)) as http_client:
        gcal = GoogleCalendarService(http_client=http_client)
        exec_res = await execute_owner_command(
            _FakeDB(),  # type: ignore[arg-type]
            tenant=tenant,
            command=llm_res.data,
            gcal_service=gcal,
            ingest_fn=fake_ingest,
        )

    assert exec_res.executed is True
    assert exec_res.gcal_event_id == "evt_block_2_5pm"
    assert exec_res.chunks_created == 1
    assert len(created_events) == 1
    assert created_events[0]["start"]["dateTime"] == "2026-11-27T14:00:00+05:30"
    assert ingested_notes == ["Clinic closed tomorrow 2 PM to 5 PM."]


@pytest.mark.asyncio
async def test_execute_resume_lead_owner_command() -> None:
    tenant = _make_tenant()
    lead = Lead(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        customer_phone="+919820012345",
        state=LeadState.ESCALATED,
        escalation_reason="Discount requested",
    )
    db = _FakeDB(lead=lead)
    cmd = OwnerCommandOutput(
        command_type="resume_lead",
        target_customer_phone="+919820012345",
        owner_confirmation_reply="Resumed AI replies for +919820012345.",
    )

    res = await execute_owner_command(db, tenant=tenant, command=cmd)  # type: ignore[arg-type]
    assert res.executed is True
    assert lead.state == LeadState.QUALIFYING
    assert lead.escalation_reason is None
    assert db.flushed is True
