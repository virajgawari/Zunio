"""Tests for Website Chat API & local calendar fallback (WhatsApp & GCal on hold)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.api.chat import get_orchestrator_fn
from app.core.db import get_db
from app.core.models import (
    Appointment,
    AppointmentStatus,
    AutomationMode,
    Lead,
    LeadState,
    Message,
    MessageDirection,
    PlanStatus,
    Tenant,
)
from app.core.orchestrator import OrchestratorResult
from app.core.rate_limit import _extract_message_tokens
from app.core.state_machine import transition_lead
from app.main import create_app
from app.services.gcal import book_local_appointment, find_local_available_slots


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


class _InMemoryChatDB:
    """Minimal AsyncSession stand-in for /api/chat tests."""

    def __init__(self, tenants: list[Tenant]) -> None:
        self.tenants = list(tenants)
        self.leads: list[Lead] = []
        self.messages: list[Message] = []
        self.appointments: list[Appointment] = []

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
        elif isinstance(obj, Appointment):
            if obj.id is None:
                obj.id = uuid.uuid4()
            if obj.created_at is None:
                obj.created_at = datetime.now(UTC)
            self.appointments.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        params = stmt.compile().params

        if "FROM tenants" in sql:
            tid = next((v for k, v in params.items() if "id" in k), None)
            matched = [t for t in self.tenants if tid is None or t.id == tid]
            return _FakeResult(matched)

        if "FROM leads" in sql:
            tid = params.get("tenant_id_1")
            phone = params.get("customer_phone_1")
            matched = [
                l
                for l in self.leads
                if (tid is None or l.tenant_id == tid)
                and (phone is None or l.customer_phone == phone)
            ]
            return _FakeResult(matched)

        if "sum(" in sql.lower() and "FROM messages" in sql:
            tid = params.get("tenant_id_1")
            return _FakeResult(
                [
                    sum(
                        _extract_message_tokens(m.token_usage)
                        for m in self.messages
                        if tid is None or m.tenant_id == tid
                    )
                ]
            )

        if "count(" in sql.lower() and "FROM messages" in sql:
            tid = params.get("tenant_id_1")
            return _FakeResult(
                [
                    sum(
                        1
                        for m in self.messages
                        if (tid is None or m.tenant_id == tid)
                        and m.direction == MessageDirection.INBOUND
                    )
                ]
            )

        if "FROM messages" in sql:
            tid = params.get("tenant_id_1")
            lid = params.get("lead_id_1")
            matched = [
                m
                for m in self.messages
                if (tid is None or m.tenant_id == tid) and (lid is None or m.lead_id == lid)
            ]
            if "DESC" in sql:
                matched = list(reversed(matched))
            return _FakeResult(matched)

        if "FROM appointments" in sql:
            tid = params.get("tenant_id_1")
            lid = params.get("lead_id_1")
            matched = [
                a
                for a in self.appointments
                if (tid is None or a.tenant_id == tid)
                and (lid is None or a.lead_id == lid)
                and a.status == AppointmentStatus.CONFIRMED
            ]
            return _FakeResult(matched)

        return _FakeResult([])


def _make_tenant(*, name: str = "SmileCare Clinic") -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name=name,
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Rao",
        owner_email=f"{uuid.uuid4().hex[:8]}@smilecare.in",
        owner_whatsapp_phone="+919820000001",
        working_hours={
            "mon": ["10:00", "12:00"],
            "tue": ["10:00", "12:00"],
            "wed": ["10:00", "12:00"],
            "thu": ["10:00", "12:00"],
            "fri": ["10:00", "12:00"],
            "sat": ["10:00", "12:00"],
        },
        automation_mode=AutomationMode.AUTOPILOT,
        plan_tier="starter",
        plan_status=PlanStatus.TRIAL,
    )


def test_web_chat_message_and_history_isolation() -> None:
    tenant_a = _make_tenant(name="Clinic A")
    tenant_b = _make_tenant(name="Clinic B")
    fake_db = _InMemoryChatDB([tenant_a, tenant_b])

    async def _fake_orchestrator(
        db: Any,
        *,
        tenant: Tenant,
        lead: Lead,
        message_text: str,
        recent_history: list[Any] | None = None,
    ) -> OrchestratorResult:
        if "discount" in message_text.lower():
            transition_lead(lead, LeadState.ESCALATED, escalation_reason="Discount requested")
            reply = "I have looped in our team to assist you personally."
            msg = Message(
                id=uuid.uuid4(),
                tenant_id=tenant.id,
                lead_id=lead.id,
                direction=MessageDirection.OUTBOUND,
                content=reply,
                agent_name="1_router",
                critic_verdict="skipped",
            )
            db.add(msg)
            return OrchestratorResult(
                status="escalated",
                reply_text=reply,
                lead_state=lead.state,
                critic_verdict="skipped",
                source_agent="1_router",
                outbound_message=msg,
            )

        if lead.state == LeadState.NEW:
            transition_lead(lead, LeadState.QUALIFYING)
        lead.interested_service = "Teeth Scaling"
        reply = "Teeth Scaling is Rs. 1500 and takes 30 minutes."
        msg = Message(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            lead_id=lead.id,
            direction=MessageDirection.OUTBOUND,
            content=reply,
            agent_name="2_rag",
            critic_verdict="approved",
        )
        db.add(msg)
        return OrchestratorResult(
            status="replied",
            reply_text=reply,
            lead_state=lead.state,
            critic_verdict="approved",
            source_agent="2_rag",
            outbound_message=msg,
        )

    app = create_app()
    app.dependency_overrides[get_db] = lambda: fake_db
    app.dependency_overrides[get_orchestrator_fn] = lambda: _fake_orchestrator

    with TestClient(app) as client:
        # 1. Send pricing inquiry
        res = client.post(
            f"/api/chat/{tenant_a.id}/messages",
            json={
                "customer_phone": "+919800001111",
                "customer_name": "Aarav",
                "message": "How much is teeth scaling?",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "replied"
        assert body["lead_state"] == "QUALIFYING"
        assert body["source_agent"] == "2_rag"
        assert body["critic_verdict"] == "approved"
        assert "1500" in body["reply_text"]
        assert len(body["messages"]) == 2

        # 2. History for tenant A returns messages; tenant B is isolated (empty)
        hist_a = client.get(f"/api/chat/{tenant_a.id}/history?customer_phone=%2B919800001111")
        assert hist_a.status_code == 200
        assert len(hist_a.json()["messages"]) == 2

        hist_b = client.get(f"/api/chat/{tenant_b.id}/history?customer_phone=%2B919800001111")
        assert hist_b.status_code == 200
        assert hist_b.json()["lead_id"] is None
        assert hist_b.json()["messages"] == []

        # 3. Escalation message transitions to ESCALATED
        esc = client.post(
            f"/api/chat/{tenant_a.id}/messages",
            json={
                "customer_phone": "+919800001111",
                "message": "Can you give me a 50% discount?",
            },
        )
        assert esc.status_code == 200
        assert esc.json()["status"] == "escalated"
        assert esc.json()["lead_state"] == "ESCALATED"
        assert esc.json()["escalation_reason"] == "Discount requested"


@pytest.mark.asyncio
async def test_local_calendar_fallback_finds_and_books_slots() -> None:
    tenant = _make_tenant()
    fake_db = _InMemoryChatDB([tenant])
    lead = Lead(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        customer_phone="+919811122233",
        customer_name="Meera",
        state=LeadState.SLOT_PROPOSED,
    )
    fake_db.add(lead)

    tz = ZoneInfo("Asia/Kolkata")
    # Friday 2026-11-27 09:30 IST
    start_from = datetime(2026, 11, 27, 9, 30, tzinfo=tz)

    slots = await find_local_available_slots(fake_db, tenant, start_from=start_from)  # type: ignore[arg-type]
    assert len(slots) >= 2
    chosen = slots[0]

    appt = await book_local_appointment(
        fake_db,  # type: ignore[arg-type]
        tenant=tenant,
        lead=lead,
        slot=chosen,
        service_name="Teeth Scaling",
        quoted_price=1500.0,
    )
    assert appt.gcal_event_id is None
    assert appt.status == AppointmentStatus.CONFIRMED
    assert appt.tenant_id == tenant.id

    # Re-querying local slots excludes the booked slot
    remaining = await find_local_available_slots(fake_db, tenant, start_from=start_from)  # type: ignore[arg-type]
    assert all(s.start_iso != chosen.start_iso for s in remaining)
    assert remaining[0].start_iso == (
        datetime.fromisoformat(chosen.start_iso) + timedelta(minutes=30)
    ).isoformat()
