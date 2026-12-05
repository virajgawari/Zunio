"""Tests for Task 6.2: Pre-Visit Safety & Intake Rules for Clinics/Salons."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.agents.booking_agent import enforce_booking_hard_rules, match_intake_rules
from app.agents.schemas import (
    BookingInput,
    BookingOutput,
    ChatTurn,
    CriticOutput,
    GroundingChunk,
    RetrievedChunk,
    RouterOutput,
    ServiceIntakeRule,
    TimeSlot,
)
from app.core.auth import create_access_token
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import (
    Appointment,
    AutomationMode,
    Lead,
    LeadState,
    PlanStatus,
    Tenant,
)
from app.core.orchestrator import process_inbound_message
from app.main import create_app
from app.services.gcal import CalendarNotConnectedError, GoogleCalendarService
from app.services.llm_client import LLMResult


class _SequencedLLMClient:
    """Returns pre-configured structured outputs in sequence and records prompts."""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def generate_structured(
        self,
        *,
        tier: str,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[Any],
        temperature: float = 0.0,
    ) -> LLMResult[Any]:
        self.calls.append(
            {
                "tier": tier,
                "schema": response_schema.__name__,
                "user_prompt": user_prompt,
            }
        )
        data = self._responses.pop(0)
        return LLMResult(
            data=data,
            provider="mock",
            model=f"mock-{tier}",
            token_usage={"total_tokens": 50},
        )


class _FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalar_one_or_none(self) -> Any:
        return self._items[0] if self._items else None

    def scalars(self) -> _FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._items)


class _InMemoryDB:
    def __init__(self) -> None:
        self.tenants: list[Tenant] = []
        self.appointments: list[Appointment] = []
        self.added: list[object] = []

    def add(self, obj: object) -> None:
        self.added.append(obj)
        if isinstance(obj, Tenant):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.tenants.append(obj)
        elif isinstance(obj, Appointment):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.appointments.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def refresh(self, _obj: object) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        params = stmt.compile().params
        if "FROM tenants" in sql:
            email = next((v for k, v in params.items() if "owner_email" in k), None)
            if email is not None:
                return _FakeResult([t for t in self.tenants if t.owner_email == email])
            tid = next((v for k, v in params.items() if k.startswith("id")), None)
            if tid is not None:
                return _FakeResult([t for t in self.tenants if t.id == tid])
            return _FakeResult(list(self.tenants))
        if "FROM appointments" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            return _FakeResult([a for a in self.appointments if a.tenant_id == tid])
        return _FakeResult([])


class _StubGCalService(GoogleCalendarService):
    def __init__(self, slots: list[TimeSlot]) -> None:
        super().__init__()
        self._slots = slots

    async def find_available_slots(self, tenant: Tenant, **_kwargs: Any) -> list[TimeSlot]:
        return list(self._slots)

    async def book_appointment(self, db: Any, **kwargs: Any) -> Appointment:
        raise CalendarNotConnectedError("Local fallback for test")


def test_match_intake_rules_service_and_wildcard() -> None:
    rules = [
        ServiceIntakeRule(
            service_keyword="Keratin",
            question="Any scalp allergies or box dye in the last 30 days?",
            required=True,
        ),
        ServiceIntakeRule(
            service_keyword="All Services",
            question="Is this your first visit or a follow-up?",
            required=True,
        ),
        ServiceIntakeRule(
            service_keyword="Root Canal",
            question="Do you have any swelling?",
            required=True,
        ),
    ]

    keratin_matches = match_intake_rules(rules, "Keratin Treatment")
    assert [r.service_keyword for r in keratin_matches] == ["Keratin", "All Services"]

    haircut_matches = match_intake_rules(rules, "Haircut")
    assert [r.service_keyword for r in haircut_matches] == ["All Services"]

    none_matches = match_intake_rules(rules, None)
    assert [r.service_keyword for r in none_matches] == ["All Services"]


def test_enforce_booking_hard_rules_blocks_confirmation_when_intake_missing() -> None:
    slot = TimeSlot(
        start_iso="2026-11-28T10:00:00+05:30",
        end_iso="2026-11-28T10:30:00+05:30",
    )
    rule = ServiceIntakeRule(
        service_keyword="Keratin",
        question="Have you had any scalp allergies or hair color in the last 30 days?",
        required=True,
    )
    payload = BookingInput(
        tenant_id=uuid.uuid4(),
        lead_id=uuid.uuid4(),
        detected_language="en",
        current_state="SLOT_PROPOSED",
        interested_service="Keratin Treatment",
        proposed_slots=[slot],
        service_intake_rules=[rule],
        message_text="Confirm 10 AM please",
    )
    premature_confirm = BookingOutput(
        action="confirm_booking",
        draft_reply="Your Keratin Treatment is booked for 10 AM!",
        selected_slot=slot,
        service_name="Keratin Treatment",
        intake_complete=False,
        intake_notes=None,
        next_state="BOOKED",
    )

    enforced = enforce_booking_hard_rules(payload, premature_confirm)
    assert enforced.action == "propose_slots"
    assert enforced.next_state == "SLOT_PROPOSED"
    assert enforced.selected_slot is None
    assert enforced.intake_complete is False
    assert enforced.newly_proposed_slots == [slot]
    assert "scalp allergies" in enforced.draft_reply.lower()


def test_enforce_booking_hard_rules_allows_confirmation_when_intake_complete() -> None:
    slot = TimeSlot(
        start_iso="2026-11-28T10:00:00+05:30",
        end_iso="2026-11-28T10:30:00+05:30",
    )
    rule = ServiceIntakeRule(
        service_keyword="Keratin",
        question="Any scalp allergies?",
        required=True,
    )
    payload = BookingInput(
        tenant_id=uuid.uuid4(),
        lead_id=uuid.uuid4(),
        detected_language="en",
        current_state="SLOT_PROPOSED",
        interested_service="Keratin Treatment",
        proposed_slots=[slot],
        service_intake_rules=[rule],
        message_text="No allergies, please confirm 10 AM",
    )
    valid_confirm = BookingOutput(
        action="confirm_booking",
        draft_reply="Booked your Keratin Treatment for 10 AM!",
        selected_slot=slot,
        service_name="Keratin Treatment",
        intake_complete=True,
        intake_notes="No scalp allergies",
        next_state="BOOKED",
    )

    enforced = enforce_booking_hard_rules(payload, valid_confirm)
    assert enforced.action == "confirm_booking"
    assert enforced.next_state == "BOOKED"
    assert enforced.selected_slot == slot
    assert enforced.intake_complete is True
    assert enforced.intake_notes == "No scalp allergies"


def test_enforce_booking_hard_rules_ignores_unrelated_service_rule() -> None:
    slot = TimeSlot(
        start_iso="2026-11-28T10:00:00+05:30",
        end_iso="2026-11-28T10:30:00+05:30",
    )
    keratin_rule = ServiceIntakeRule(
        service_keyword="Keratin",
        question="Any scalp allergies?",
        required=True,
    )
    payload = BookingInput(
        tenant_id=uuid.uuid4(),
        lead_id=uuid.uuid4(),
        detected_language="en",
        current_state="SLOT_PROPOSED",
        interested_service="Haircut",
        proposed_slots=[slot],
        service_intake_rules=[keratin_rule],
        message_text="Confirm 10 AM",
    )
    confirm = BookingOutput(
        action="confirm_booking",
        draft_reply="Your Haircut is confirmed for 10 AM!",
        selected_slot=slot,
        service_name="Haircut",
        next_state="BOOKED",
    )

    enforced = enforce_booking_hard_rules(payload, confirm)
    assert enforced.action == "confirm_booking"
    assert enforced.next_state == "BOOKED"


@pytest.mark.asyncio
async def test_orchestrator_enforces_previsit_intake_and_persists_appointment_notes() -> None:
    slot = TimeSlot(
        start_iso="2026-11-28T10:00:00+05:30",
        end_iso="2026-11-28T10:30:00+05:30",
    )
    chunk_id = uuid.uuid4()
    tenant = Tenant(
        id=uuid.uuid4(),
        business_name="Aura Hair & Skin Salon",
        business_category="salon",
        timezone="Asia/Kolkata",
        owner_name="Meera",
        owner_email="meera@aurasalon.in",
        owner_whatsapp_phone="+919820012345",
        working_hours={"sat": ["10:00", "18:00"]},
        service_intake_rules=[
            {
                "service_keyword": "Keratin",
                "question": "Any scalp allergies or hair color in the last 30 days?",
                "required": True,
            }
        ],
        automation_mode=AutomationMode.AUTOPILOT,
        plan_status=PlanStatus.ACTIVE,
    )
    lead = Lead(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        customer_phone="+919900011223",
        customer_name="Aditi",
        preferred_language="en",
        state=LeadState.SLOT_PROPOSED,
        interested_service="Keratin Treatment",
        proposed_slots=[slot.model_dump(mode="json")],
    )

    async def _chunk_retriever(_db: Any, _tid: uuid.UUID, _q: str) -> list[RetrievedChunk]:
        return [
            RetrievedChunk(
                chunk_id=chunk_id,
                source_label="Salon Rate Card",
                content="Keratin Treatment: Rs. 3500",
                similarity=0.95,
            )
        ]

    db = _InMemoryDB()
    gcal = _StubGCalService([slot])

    # Turn 1: Customer tries to confirm without answering pre-visit safety check.
    # Even if LLM attempts confirm_booking without intake_notes, Agent 3 hard rules block it.
    llm_turn1 = _SequencedLLMClient(
        [
            RouterOutput(
                detected_language="en",
                intent="slot_confirmation",
                sentiment="positive",
                extracted_service="Keratin Treatment",
                target_agent="3_booking",
            ),
            BookingOutput(
                action="confirm_booking",
                draft_reply="Booked for 10 AM!",
                selected_slot=slot,
                service_name="Keratin Treatment",
                quoted_price=3500.0,
                intake_complete=False,
                intake_notes=None,
                cited_chunk_ids=[chunk_id],
                next_state="BOOKED",
            ),
            CriticOutput(approved=True, violation_type="none", reason="Safe intake question."),
        ]
    )

    res1 = await process_inbound_message(
        db,  # type: ignore[arg-type]
        tenant=tenant,
        lead=lead,
        message_text="Yes, confirm 10 AM",
        llm_client=llm_turn1,  # type: ignore[arg-type]
        gcal_service=gcal,
        chunk_retriever=_chunk_retriever,
    )
    assert res1.status == "replied"
    assert res1.lead_state == LeadState.SLOT_PROPOSED
    assert res1.appointment is None
    assert "scalp allergies" in (res1.reply_text or "").lower()
    # Verify BookingInput JSON sent to LLM included service_intake_rules
    booking_call = next(c for c in llm_turn1.calls if c["schema"] == "BookingOutput")
    assert "service_intake_rules" in booking_call["user_prompt"]
    assert "scalp allergies" in booking_call["user_prompt"]

    # Turn 2: Customer answers the safety question and confirms slot -> BOOKED + notes persisted
    llm_turn2 = _SequencedLLMClient(
        [
            RouterOutput(
                detected_language="en",
                intent="slot_confirmation",
                sentiment="positive",
                extracted_service="Keratin Treatment",
                target_agent="3_booking",
            ),
            BookingOutput(
                action="confirm_booking",
                draft_reply="Thank you! Your Keratin Treatment is confirmed for 10:00 AM.",
                selected_slot=slot,
                service_name="Keratin Treatment",
                quoted_price=3500.0,
                customer_name="Aditi",
                intake_complete=True,
                intake_notes="No scalp allergies; no hair color in last 30 days",
                cited_chunk_ids=[chunk_id],
                next_state="BOOKED",
            ),
            CriticOutput(approved=True, violation_type="none", reason="Grounded & intake complete."),
        ]
    )

    res2 = await process_inbound_message(
        db,  # type: ignore[arg-type]
        tenant=tenant,
        lead=lead,
        message_text="No allergies and no hair color recently. Please book 10 AM.",
        recent_history=[
            ChatTurn(role="assistant", content=res1.reply_text or ""),
        ],
        llm_client=llm_turn2,  # type: ignore[arg-type]
        gcal_service=gcal,
        chunk_retriever=_chunk_retriever,
    )
    assert res2.status == "replied"
    assert res2.lead_state == LeadState.BOOKED
    assert res2.appointment is not None
    assert res2.appointment.notes == "Pre-visit intake: No scalp allergies; no hair color in last 30 days"


def test_onboarding_intake_rules_api_crud_and_tenant_isolation() -> None:
    db = _InMemoryDB()
    settings = Settings(secret_key="intake-test-secret", auth_enforced=True)
    app = create_app()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)

    t1 = Tenant(
        id=uuid.uuid4(),
        business_name="SmileCare Dental",
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Ananya",
        owner_email="ananya@smilecare.in",
        owner_whatsapp_phone="+919820012345",
        public_slug="smilecare-dental",
        role="vendor",
        service_intake_rules=[],
        working_hours={"mon": ["10:00", "19:00"]},
        automation_mode=AutomationMode.DRAFT,
        plan_tier="starter",
        plan_status=PlanStatus.TRIAL,
        created_at=datetime.now(UTC),
    )
    t2 = Tenant(
        id=uuid.uuid4(),
        business_name="Glow Salon",
        business_category="salon",
        timezone="Asia/Kolkata",
        owner_name="Riya",
        owner_email="riya@glow.in",
        owner_whatsapp_phone="+919820099999",
        public_slug="glow-salon",
        role="vendor",
        service_intake_rules=[],
        working_hours={"mon": ["10:00", "19:00"]},
        automation_mode=AutomationMode.DRAFT,
        plan_tier="starter",
        plan_status=PlanStatus.TRIAL,
        created_at=datetime.now(UTC),
    )
    db.add(t1)
    db.add(t2)

    token_t1 = create_access_token(
        tenant_id=t1.id, email=t1.owner_email, role="vendor", settings=settings
    )
    headers_t1 = {"Authorization": f"Bearer {token_t1}"}

    # PUT rules for own tenant succeeds
    put_res = client.put(
        f"/api/onboarding/tenants/{t1.id}/intake-rules",
        headers=headers_t1,
        json={
            "rules": [
                {
                    "service_keyword": "Root Canal",
                    "question": "Is this your first visit or a follow-up?",
                    "required": True,
                }
            ]
        },
    )
    assert put_res.status_code == 200
    assert len(put_res.json()["rules"]) == 1
    assert put_res.json()["rules"][0]["service_keyword"] == "Root Canal"

    # GET rules returns persisted rules
    get_res = client.get(f"/api/onboarding/tenants/{t1.id}/intake-rules", headers=headers_t1)
    assert get_res.status_code == 200
    assert get_res.json()["rules"][0]["question"] == "Is this your first visit or a follow-up?"

    # GET tenant also includes service_intake_rules
    tenant_res = client.get(f"/api/onboarding/tenants/{t1.id}", headers=headers_t1)
    assert tenant_res.status_code == 200
    assert len(tenant_res.json()["service_intake_rules"]) == 1

    # Cross-tenant PUT / GET is strictly blocked with 403
    cross_put = client.put(
        f"/api/onboarding/tenants/{t2.id}/intake-rules",
        headers=headers_t1,
        json={"rules": []},
    )
    assert cross_put.status_code == 403
    cross_get = client.get(f"/api/onboarding/tenants/{t2.id}/intake-rules", headers=headers_t1)
    assert cross_get.status_code == 403
