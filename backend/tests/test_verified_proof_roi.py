"""Tests for Task 6.1: Verified Price Proof UI & Revenue-Protected ROI Strip."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from app.api.chat import get_orchestrator_fn, get_rate_limiter
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import (
    Appointment,
    AppointmentStatus,
    AutomationMode,
    KnowledgeChunk,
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


class _ProofRoiDB:
    def __init__(
        self,
        *,
        tenants: list[Tenant],
        chunks: list[KnowledgeChunk],
        leads: list[Lead],
        messages: list[Message],
        appointments: list[Appointment],
    ) -> None:
        self.tenants = list(tenants)
        self.chunks = list(chunks)
        self.leads = list(leads)
        self.messages = list(messages)
        self.appointments = list(appointments)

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
            tid = next((v for k, v in params.items() if k.startswith("id")), None)
            return _FakeResult([t for t in self.tenants if tid is None or t.id == tid])

        if "count(knowledge_chunks.id)" in sql.lower():
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            return _FakeResult(
                [sum(1 for c in self.chunks if c.tenant_id == tid and c.is_active)]
            )

        if "FROM knowledge_chunks" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            return _FakeResult([c for c in self.chunks if tid is None or c.tenant_id == tid])

        if "FROM leads" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            lid = next((v for k, v in params.items() if k.startswith("id_")), None)
            phone = next((v for k, v in params.items() if "customer_phone" in k), None)
            return _FakeResult(
                [
                    l
                    for l in self.leads
                    if (tid is None or l.tenant_id == tid)
                    and (lid is None or l.id == lid)
                    and (phone is None or l.customer_phone == phone)
                ]
            )

        if "sum(" in sql.lower() and "FROM messages" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            return _FakeResult(
                [
                    sum(
                        _extract_message_tokens(m.token_usage)
                        for m in self.messages
                        if tid is None or m.tenant_id == tid
                    )
                ]
            )

        if "count(messages.id)" in sql.lower():
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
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

        if "count(*)" in sql.lower() and "FROM messages" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            return _FakeResult(
                [
                    sum(
                        1
                        for m in self.messages
                        if m.tenant_id == tid and getattr(m, "agent_name", None) == "4_chaser"
                    )
                ]
            )

        if "FROM messages" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            lid = next((v for k, v in params.items() if "lead_id" in k), None)
            matched = [
                m
                for m in self.messages
                if (tid is None or m.tenant_id == tid)
                and (lid is None or m.lead_id == lid)
            ]
            if "DESC" in sql:
                matched = list(reversed(matched))
            return _FakeResult(matched)

        if "FROM appointments" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            lid = next((v for k, v in params.items() if "lead_id" in k), None)
            return _FakeResult(
                [
                    a
                    for a in self.appointments
                    if (tid is None or a.tenant_id == tid)
                    and (lid is None or a.lead_id == lid)
                    and a.status == AppointmentStatus.CONFIRMED
                ]
            )

        return _FakeResult([])


def test_dashboard_roi_strip_and_tenant_scoped_citations() -> None:
    ist = ZoneInfo("Asia/Kolkata")
    t1 = Tenant(
        id=uuid.uuid4(),
        business_name="SmileCare Dental",
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Ananya",
        owner_email="ananya@smilecare.in",
        owner_whatsapp_phone="+919820012345",
        public_slug="smilecare-dental",
        working_hours={"mon": ["10:00", "19:00"], "tue": ["10:00", "19:00"]},
        automation_mode=AutomationMode.AUTOPILOT,
        plan_tier="starter",
        plan_status=PlanStatus.ACTIVE,
        created_at=datetime.now(UTC),
    )
    t2 = Tenant(
        id=uuid.uuid4(),
        business_name="Other Salon",
        business_category="salon",
        timezone="Asia/Kolkata",
        owner_name="Meera",
        owner_email="meera@othersalon.in",
        owner_whatsapp_phone="+919820099999",
        public_slug="other-salon",
        working_hours={"mon": ["10:00", "19:00"]},
        automation_mode=AutomationMode.AUTOPILOT,
        plan_tier="starter",
        plan_status=PlanStatus.ACTIVE,
        created_at=datetime.now(UTC),
    )

    chunk_t1 = KnowledgeChunk(
        id=uuid.uuid4(),
        tenant_id=t1.id,
        source_type="pdf",
        source_label="Dental Rate Card 2026.pdf",
        content="Teeth Scaling & Polishing: Rs. 1,500 (30 mins). Root Canal: Rs. 4,500.",
        embedding=[0.0] * 768,
        is_active=True,
    )
    chunk_t2 = KnowledgeChunk(
        id=uuid.uuid4(),
        tenant_id=t2.id,
        source_type="manual",
        source_label="Secret Salon Prices",
        content="Haircut: Rs. 800.",
        embedding=[0.0] * 768,
        is_active=True,
    )

    lead_booked = Lead(
        id=uuid.uuid4(),
        tenant_id=t1.id,
        customer_phone="+919900011111",
        customer_name="Priya",
        preferred_language="en",
        state=LeadState.BOOKED,
    )
    lead_discount = Lead(
        id=uuid.uuid4(),
        tenant_id=t1.id,
        customer_phone="+919900022222",
        customer_name="Rohan",
        preferred_language="en",
        state=LeadState.ESCALATED,
        escalation_reason="Customer requested 50% discount",
    )
    lead_critic = Lead(
        id=uuid.uuid4(),
        tenant_id=t1.id,
        customer_phone="+919900033333",
        customer_name="Neha",
        preferred_language="en",
        state=LeadState.ESCALATED,
        escalation_reason="Critic rejected (unverified_price): Price not in rate card",
    )

    # Monday 22:30 IST -> after-hours (working hours end at 19:00)
    mon_night = datetime(2026, 11, 23, 22, 30, tzinfo=ist)
    # Monday 14:00 IST -> inside business hours
    mon_day = datetime(2026, 11, 23, 14, 0, tzinfo=ist)
    # Sunday 12:00 IST -> closed day -> after-hours
    sun_noon = datetime(2026, 11, 29, 12, 0, tzinfo=ist)

    appts = [
        Appointment(
            id=uuid.uuid4(),
            tenant_id=t1.id,
            lead_id=lead_booked.id,
            service_name="Root Canal",
            quoted_price=Decimal("4500.00"),
            currency="INR",
            start_time=mon_night + timedelta(days=1),
            end_time=mon_night + timedelta(days=1, minutes=45),
            status=AppointmentStatus.CONFIRMED,
            created_at=mon_night,
        ),
        Appointment(
            id=uuid.uuid4(),
            tenant_id=t1.id,
            lead_id=lead_booked.id,
            service_name="Teeth Scaling",
            quoted_price=Decimal("1500.00"),
            currency="INR",
            start_time=mon_day + timedelta(days=1),
            end_time=mon_day + timedelta(days=1, minutes=30),
            status=AppointmentStatus.CONFIRMED,
            created_at=mon_day,
        ),
        Appointment(
            id=uuid.uuid4(),
            tenant_id=t1.id,
            lead_id=lead_booked.id,
            service_name="Consultation",
            quoted_price=Decimal("500.00"),
            currency="INR",
            start_time=sun_noon + timedelta(days=1),
            end_time=sun_noon + timedelta(days=1, minutes=30),
            status=AppointmentStatus.CONFIRMED,
            created_at=sun_noon,
        ),
    ]

    messages = [
        Message(
            id=uuid.uuid4(),
            tenant_id=t1.id,
            lead_id=lead_booked.id,
            direction=MessageDirection.OUTBOUND,
            content="Teeth Scaling is Rs. 1,500.",
            agent_name="2_rag",
            # Deliberately include t2's chunk_id to verify tenant isolation blocks it
            cited_chunk_ids=[chunk_t1.id, chunk_t2.id],
            critic_verdict="approved",
            created_at=mon_day,
        ),
        Message(
            id=uuid.uuid4(),
            tenant_id=t1.id,
            lead_id=lead_critic.id,
            direction=MessageDirection.OUTBOUND,
            content="I have looped in our team to assist you personally.",
            agent_name="5_critic",
            cited_chunk_ids=[],
            critic_verdict="rejected",
            created_at=mon_night,
        ),
    ]

    db = _ProofRoiDB(
        tenants=[t1, t2],
        chunks=[chunk_t1, chunk_t2],
        leads=[lead_booked, lead_discount, lead_critic],
        messages=messages,
        appointments=appts,
    )
    app = create_app()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    ov_res = client.get(f"/api/dashboard/{t1.id}/overview")
    assert ov_res.status_code == 200
    stats = ov_res.json()["stats"]

    assert stats["confirmed_appointments"] == 3
    assert stats["confirmed_bookings_value"] == 6500.0
    assert stats["after_hours_bookings_count"] == 2
    assert stats["after_hours_bookings_value"] == 5000.0
    assert stats["bookings_currency"] == "INR"
    # 1 critic rejection + 1 discount-escalated lead (not double-counting lead_critic)
    assert stats["price_guardrails_triggered"] == 2
    assert stats["verified_replies_count"] == 1

    # Verify tenant-scoped citation resolution on dashboard messages
    msg_res = client.get(f"/api/dashboard/{t1.id}/leads/{lead_booked.id}/messages")
    assert msg_res.status_code == 200
    msg_list = msg_res.json()
    assert len(msg_list) == 1
    cited = msg_list[0]["cited_sources"]
    assert len(cited) == 1
    assert cited[0]["chunk_id"] == str(chunk_t1.id)
    assert cited[0]["source_label"] == "Dental Rate Card 2026.pdf"
    assert cited[0]["source_type"] == "pdf"
    assert "Rs. 1,500" in cited[0]["excerpt"]


def test_web_chat_returns_verified_cited_sources() -> None:
    t1 = Tenant(
        id=uuid.uuid4(),
        business_name="SmileCare Dental",
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Ananya",
        owner_email="ananya@smilecare.in",
        owner_whatsapp_phone="+919820012345",
        public_slug="smilecare-dental",
        working_hours={"mon": ["10:00", "19:00"]},
        automation_mode=AutomationMode.AUTOPILOT,
        plan_status=PlanStatus.TRIAL,
        monthly_token_cap=500000,
    )
    chunk_t1 = KnowledgeChunk(
        id=uuid.uuid4(),
        tenant_id=t1.id,
        source_type="manual",
        source_label="Clinic Rate Card",
        content="Consultation Fee: Rs. 500. Teeth Cleaning: Rs. 1,500.",
        embedding=[0.0] * 768,
        is_active=True,
    )
    db = _ProofRoiDB(tenants=[t1], chunks=[chunk_t1], leads=[], messages=[], appointments=[])
    limiter = SlidingWindowRateLimiter()
    settings = Settings(secret_key="chat-proof-test-secret")

    async def _fake_orch(session, *, tenant, lead, message_text, recent_history=None):
        reply = "Consultation Fee is Rs. 500 and Teeth Cleaning is Rs. 1,500."
        session.add(
            Message(
                id=uuid.uuid4(),
                tenant_id=tenant.id,
                lead_id=lead.id,
                direction=MessageDirection.OUTBOUND,
                content=reply,
                agent_name="2_rag",
                cited_chunk_ids=[chunk_t1.id],
                critic_verdict="approved",
            )
        )
        lead.state = LeadState.QUALIFYING
        return OrchestratorResult(
            status="replied",
            reply_text=reply,
            lead_state=LeadState.QUALIFYING,
            source_agent="2_rag",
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

    res = client.post(
        f"/api/chat/{t1.id}/messages",
        json={"customer_phone": "+919800100001", "message": "What is the consultation fee?"},
    )
    assert res.status_code == 200
    body = res.json()
    assert len(body["cited_sources"]) == 1
    assert body["cited_sources"][0]["source_label"] == "Clinic Rate Card"
    assert body["cited_sources"][0]["source_type"] == "manual"
    assert len(body["messages"][-1]["cited_sources"]) == 1

    hist = client.get(
        f"/api/chat/{t1.id}/history",
        params={"customer_phone": "+919800100001"},
    )
    assert hist.status_code == 200
    assert len(hist.json()["messages"][-1]["cited_sources"]) == 1
