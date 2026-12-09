"""Tests for Live Token Queue Mode, Dual WhatsApp Alerts, Day Calendar, and Orchestrator."""

from __future__ import annotations

import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost:5432/test")
os.environ.setdefault("SECRET_KEY", "test-secret-key-at-least-32-chars-long")
os.environ.setdefault("CRON_SECRET", "test-cron-secret")

from app.agents.schemas import BookingOutput, CriticOutput, RouterOutput
from app.core.auth import AuthClaims, require_tenant_owner
from app.core.db import get_db
from app.core.models import (
    Appointment,
    AppointmentStatus,
    AutomationMode,
    Lead,
    LeadState,
    Message,
    PlanStatus,
    QueueToken,
    QueueTokenStatus,
    Tenant,
)
from app.core.orchestrator import process_inbound_message
from app.core.rate_limit import rate_limiter
from app.main import create_app
from app.services import queue as queue_svc

IST = ZoneInfo("Asia/Kolkata")


class _FakeResult:
    def __init__(self, items: list[Any], scalar_value: Any = None) -> None:
        self._items = items
        self._scalar = scalar_value

    def scalar_one_or_none(self) -> Any:
        if self._scalar is not None:
            return self._scalar
        return self._items[0] if self._items else None

    def scalar_one(self) -> Any:
        if self._scalar is not None:
            return self._scalar
        return self._items[0] if self._items else None

    def scalars(self) -> "_FakeResult":
        return self

    def all(self) -> list[Any]:
        return list(self._items)

    def first(self) -> Any:
        return self._items[0] if self._items else None


class _QueueAndCalDB:
    def __init__(self, tenants: list[Tenant]) -> None:
        self.tenants = list(tenants)
        self.tokens: list[QueueToken] = []
        self.appointments: list[Appointment] = []
        self.messages: list[Message] = []

    def add(self, obj: object) -> None:
        if isinstance(obj, QueueToken):
            if obj.created_at is None:
                obj.created_at = datetime.now(timezone.utc)
            self.tokens.append(obj)
        elif isinstance(obj, Appointment):
            self.appointments.append(obj)
        elif isinstance(obj, Message):
            self.messages.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        params = stmt.compile().params

        if "FROM tenants" in sql:
            slug = next((v for k, v in params.items() if "public_slug" in k), None)
            if slug is not None:
                return _FakeResult([t for t in self.tenants if t.public_slug == slug])
            tid = next((v for k, v in params.items() if k.startswith("id")), None)
            return _FakeResult([t for t in self.tenants if tid is None or t.id == tid])

        if "max(queue_tokens.token_number)" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            qdate = next((v for k, v in params.items() if "queue_date" in k), None)
            skey = next((v for k, v in params.items() if "session_key" in k), None)
            nums = [
                t.token_number
                for t in self.tokens
                if (tid is None or t.tenant_id == tid)
                and (qdate is None or t.queue_date == qdate)
                and (skey is None or t.session_key == skey)
                and t.token_number is not None
            ]
            return _FakeResult([], scalar_value=max(nums) if nums else None)

        if "FROM queue_tokens" in sql:
            tok_id = next((v for k, v in params.items() if k.startswith("id")), None)
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            qdate = next((v for k, v in params.items() if "queue_date" in k), None)
            skey = next((v for k, v in params.items() if "session_key" in k), None)
            cphone = next((v for k, v in params.items() if "customer_phone" in k), None)
            st = next((v for k, v in params.items() if k.startswith("status")), None)
            rows = [
                t
                for t in self.tokens
                if (tok_id is None or t.id == tok_id)
                and (tid is None or t.tenant_id == tid)
                and (qdate is None or t.queue_date == qdate)
                and (skey is None or t.session_key == skey)
                and (cphone is None or t.customer_phone == cphone)
                and (
                    st is None
                    or (t.status in st if isinstance(st, (list, tuple, set)) else t.status == st)
                )
            ]
            # Handle status != 'cancelled' in get_public_queue
            if "!= :" in sql:
                excl = next((v for k, v in params.items() if k.startswith("status")), None)
                rows = [t for t in self.tokens if (tid is None or t.tenant_id == tid) and (qdate is None or t.queue_date == qdate) and (skey is None or t.session_key == skey) and (cphone is None or t.customer_phone == cphone) and t.status != excl]
            return _FakeResult(rows)

        if "FROM appointments" in sql:
            aid = next((v for k, v in params.items() if k.startswith("id")), None)
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            st = next((v for k, v in params.items() if k.startswith("status")), None)
            return _FakeResult(
                [
                    a
                    for a in self.appointments
                    if (aid is None or a.id == aid)
                    and (tid is None or a.tenant_id == tid)
                    and (
                        st is None
                        or (a.status in st if isinstance(st, (list, tuple, set)) else a.status == st)
                    )
                ]
            )

        return _FakeResult([])


def _make_clinic(name: str = "Arogya Clinic", slug: str = "arogya") -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name=name,
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Sharma",
        owner_email=f"{slug}@example.com",
        owner_whatsapp_phone="+919820012345",
        public_slug=slug,
        working_hours={"mon": ["10:00", "13:00"], "tue": ["10:00", "13:00"], "wed": ["10:00", "13:00"], "thu": ["10:00", "13:00"], "fri": ["10:00", "13:00"], "sat": ["10:00", "13:00"], "sun": ["10:00", "13:00"]},
        automation_mode=AutomationMode.AUTOPILOT,
        plan_status=PlanStatus.ACTIVE,
        booking_mode="token_queue",
        avg_token_minutes=7,
        queue_sessions=[
            {"key": "morning", "label": "Morning OPD", "start": "10:00", "end": "13:00", "max_tokens": 40}
        ],
        queue_notify_ahead=[3, 1],
    )


def _client_for(db: _QueueAndCalDB, owner_tenant: Tenant) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_tenant_owner] = lambda: AuthClaims(
        sub=owner_tenant.owner_email,
        email=owner_tenant.owner_email,
        role="vendor",
        tenant_id=str(owner_tenant.id),
        iat=0,
        exp=9_999_999_999,
    )
    return TestClient(app)


# ---------------------------------------------------------------------------
# Token Queue Flow: Request -> Approve -> Next -> Dual Alerts -> PII Safety
# ---------------------------------------------------------------------------


def test_token_queue_approve_and_next_alerts() -> None:
    rate_limiter.reset()
    clinic = _make_clinic()
    db = _QueueAndCalDB([clinic])
    client = _client_for(db, clinic)

    # 1. Five patients request tokens from public link -> all start as pending_approval with no number
    token_ids: list[str] = []
    for idx, (pname, phone) in enumerate(
        [
            ("Ramesh", "9820000001"),
            ("Suresh", "9820000002"),
            ("Priya", "9820000003"),
            ("Anjali", "9820000004"),
            ("Vikram", "9820000005"),
        ]
    ):
        res = client.post(
            f"/api/public/{clinic.public_slug}/queue/request",
            json={"customer_name": pname, "customer_phone": phone, "session_key": "morning"},
        )
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["status"] == "pending_approval"
        assert body["clinic_wa_me_url"].startswith("https://wa.me/")
        token_ids.append(body["token_id"])

    # Public queue tracker must NOT expose other patients' names/phones
    pub = client.get(f"/api/public/{clinic.public_slug}/queue?session_key=morning")
    assert pub.status_code == 200
    pub_json = pub.json()
    assert pub_json["now_serving_number"] is None
    assert pub_json["waiting_count"] == 0
    assert pub_json["my_token"] is None

    # 2. Receptionist approves all 5 -> sequential tokens #1..#5 assigned + wa.me links returned
    for expected_num, tid in enumerate(token_ids, start=1):
        app_res = client.post(f"/api/desk/{clinic.id}/tokens/{tid}/approve")
        assert app_res.status_code == 200, app_res.text
        app_body = app_res.json()
        assert app_body["token"]["token_number"] == expected_num
        assert app_body["token"]["status"] == "waiting"
        assert f"Token #{expected_num}" in app_body["alert"]["message_text"]
        assert app_body["alert"]["sent_via_cloud_api"] is False
        assert app_body["alert"]["wa_me_url"].startswith("https://wa.me/")

    # 3. Receptionist taps "Next Patient" -> #1 called, #2 (1 ahead) & #4 (3 ahead) alerted!
    nxt = client.post(f"/api/desk/{clinic.id}/queue/next", json={"session_key": "morning"})
    assert nxt.status_code == 200, nxt.text
    nxt_body = nxt.json()
    assert nxt_body["snapshot"]["now_serving"]["token_number"] == 1
    assert len(nxt_body["snapshot"]["waiting"]) == 4

    alert_nums = {(a["token_number"], a["people_ahead"]) for a in nxt_body["alerts"]}
    assert (1, 0) in alert_nums
    assert (2, 1) in alert_nums
    assert (4, 3) in alert_nums

    # 4. Public tracker with patient #4's phone shows their exact countdown
    pub4 = client.get(
        f"/api/public/{clinic.public_slug}/queue?session_key=morning&phone=9820000004"
    )
    assert pub4.status_code == 200
    assert pub4.json()["my_token"]["token_number"] == 4
    assert pub4.json()["my_token"]["people_ahead"] == 3
    assert pub4.json()["my_token"]["est_wait_minutes"] == 21  # 3 * 7 min


def test_walkin_pause_and_skip() -> None:
    rate_limiter.reset()
    clinic = _make_clinic()
    db = _QueueAndCalDB([clinic])
    client = _client_for(db, clinic)

    # Walk-in immediately gets token #1 in waiting
    w = client.post(
        f"/api/desk/{clinic.id}/tokens/walkin",
        json={"customer_name": "Walkin Guy", "customer_phone": "9811112222", "session_key": "morning"},
    )
    assert w.status_code == 201
    assert w.json()["token"]["token_number"] == 1
    assert w.json()["token"]["status"] == "waiting"

    # Pause queue blocks public requests
    p = client.patch(f"/api/desk/{clinic.id}/config", json={"queue_paused": True})
    assert p.status_code == 200
    assert p.json()["queue_paused"] is True

    blocked = client.post(
        f"/api/public/{clinic.public_slug}/queue/request",
        json={"customer_name": "Blocked", "customer_phone": "9811113333"},
    )
    assert blocked.status_code == 409

    # Skip token #1
    sk = client.post(f"/api/desk/{clinic.id}/tokens/{w.json()['token']['id']}/skip")
    assert sk.status_code == 200
    assert sk.json()["status"] == "skipped"


@pytest.mark.asyncio
async def test_cloud_api_alert_dispatch_when_connected() -> None:
    clinic = _make_clinic()
    clinic.whatsapp_phone_id = "123456789"
    clinic.whatsapp_access_token = "meta-secret-token"
    db = _QueueAndCalDB([clinic])

    sent_calls: list[dict[str, str]] = []

    class _FakeWAClient:
        async def send_text_message(
            self, *, phone_number_id: str, access_token: str, to_phone: str, body: str
        ) -> str:
            sent_calls.append({"to": to_phone, "body": body})
            return "wamid.test"

    req = await queue_svc.request_token(
        db,
        clinic,
        customer_name="Meera",
        customer_phone="+919820099999",
        session_key="morning",
        source="whatsapp",
    )
    tok, alert = await queue_svc.approve_token(
        db, clinic, req.id, web_base_url="https://app.example.com", whatsapp_client=_FakeWAClient()  # type: ignore[arg-type]
    )
    assert tok.token_number == 1
    assert alert.sent_via_cloud_api is True
    assert len(sent_calls) == 1
    assert "Token #1" in sent_calls[0]["body"]


@pytest.mark.asyncio
async def test_dispatch_queue_whatsapp_decrypts_encrypted_token() -> None:
    from app.core.config import get_settings
    from app.core.security import encrypt_token

    clinic = _make_clinic()
    clinic.whatsapp_phone_id = "123456789"
    clinic.whatsapp_access_token = encrypt_token("EAAB-plain-meta-token", get_settings())

    seen_tokens: list[str] = []

    class _FakeWAClient:
        async def send_text_message(
            self, *, phone_number_id: str, access_token: str, to_phone: str, body: str
        ) -> str:
            seen_tokens.append(access_token)
            return "wamid.decrypted"

    sent, _ = await queue_svc.dispatch_queue_whatsapp(
        clinic,
        "+919820099999",
        "Token #1 ready",
        whatsapp_client=_FakeWAClient(),  # type: ignore[arg-type]
    )
    assert sent is True
    assert seen_tokens == ["EAAB-plain-meta-token"]


# ---------------------------------------------------------------------------
# Day Calendar & Pending Approval Appointments
# ---------------------------------------------------------------------------


def test_day_calendar_and_appointment_approval() -> None:
    clinic = _make_clinic()
    clinic.booking_mode = "time_slots"
    db = _QueueAndCalDB([clinic])
    client = _client_for(db, clinic)

    tomorrow = (datetime.now(IST) + timedelta(days=1)).date()
    pending_appt = Appointment(
        id=uuid.uuid4(),
        tenant_id=clinic.id,
        lead_id=None,
        kind="booking",
        source="ai",
        customer_name="Kiran",
        customer_phone="+919820055555",
        service_name="Consultation",
        start_time=datetime(tomorrow.year, tomorrow.month, tomorrow.day, 10, 0, tzinfo=IST),
        end_time=datetime(tomorrow.year, tomorrow.month, tomorrow.day, 10, 30, tzinfo=IST),
        status=AppointmentStatus.PENDING_APPROVAL,
    )
    db.appointments.append(pending_appt)

    day_res = client.get(
        f"/api/dashboard/{clinic.id}/appointments/day?date={tomorrow.isoformat()}&duration_minutes=30"
    )
    assert day_res.status_code == 200, day_res.text
    day_body = day_res.json()
    assert len(day_body["appointments"]) == 1
    assert day_body["appointments"][0]["status"] == "pending_approval"

    # 10:00-10:30 must NOT appear in open_slots while pending_approval
    open_starts = {s["start_iso"][11:16] for s in day_body["open_slots"]}
    assert "10:00" not in open_starts
    assert "10:30" in open_starts

    # Receptionist approves it -> confirmed
    ap_res = client.post(
        f"/api/dashboard/{clinic.id}/appointments/{pending_appt.id}/approve"
    )
    assert ap_res.status_code == 200
    assert ap_res.json()["status"] == "confirmed"


# ---------------------------------------------------------------------------
# Orchestrator Token Queue Integration
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_orchestrator_token_queue_creates_pending_token() -> None:
    clinic = _make_clinic()
    db = _QueueAndCalDB([clinic])
    lead = Lead(
        id=uuid.uuid4(),
        tenant_id=clinic.id,
        customer_phone="+919820077777",
        customer_name="Asha",
        state=LeadState.QUALIFYING,
        preferred_language="en",
    )

    class _FakeLLM:
        async def generate_structured(self, *, response_schema: Any, **kwargs: Any) -> Any:
            from app.services.llm_client import LLMResult

            if response_schema is RouterOutput:
                return LLMResult(
                    data=RouterOutput(
                        intent="booking_request",
                        sentiment="neutral",
                        detected_language="en",
                        target_agent="3_booking",
                        extracted_service="Consultation",
                    ),
                    provider="fake",
                    model="fake",
                    token_usage={},
                )
            if response_schema is BookingOutput:
                import json
                from app.agents.schemas import TimeSlot

                prompt_data = json.loads(kwargs["user_prompt"])
                first_slot = prompt_data["available_slots"][0]
                now_slot = TimeSlot(
                    start_iso=first_slot["start_iso"],
                    end_iso=first_slot["end_iso"],
                )
                return LLMResult(
                    data=BookingOutput(
                        action="confirm_booking",
                        draft_reply="Your Consultation slot is booked and confirmed!",
                        selected_slot=now_slot,
                        service_name="Consultation",
                        next_state="BOOKED",
                    ),
                    provider="fake",
                    model="fake",
                    token_usage={},
                )
            return LLMResult(
                data=CriticOutput(
                    approved=True,
                    violation_type="none",
                    reason="ok",
                    should_escalate=False,
                ),
                provider="fake",
                model="fake",
                token_usage={},
            )

    res = await process_inbound_message(
        db,  # type: ignore[arg-type]
        tenant=clinic,
        lead=lead,
        message_text="Book me a token for morning OPD",
        recent_history=[],
        llm_client=_FakeLLM(),  # type: ignore[arg-type]
        chunk_retriever=lambda _db, _tid, _q: _async_empty(),  # type: ignore[arg-type]
    )
    assert res.lead_state == LeadState.BOOKED
    assert len(db.tokens) == 1
    assert db.tokens[0].status == QueueTokenStatus.PENDING_APPROVAL.value
    assert db.tokens[0].token_number is None
    assert db.tokens[0].source == "whatsapp"
    token_cards = [a for a in res.attachments if a.type == "token"]
    assert len(token_cards) == 1
    assert token_cards[0].url is not None and f"/q/{clinic.public_slug}" in token_cards[0].url
    reply_lower = res.reply_text.lower()
    assert "approval" in reply_lower
    assert "token" in reply_lower
    assert "booked" not in reply_lower
    assert "confirmed" not in reply_lower


@pytest.mark.asyncio
async def test_approve_advance_and_cancel_record_chat_messages_with_token_card() -> None:
    clinic = _make_clinic()
    db = _QueueAndCalDB([clinic])
    lead_id = uuid.uuid4()

    req = await queue_svc.request_token(
        db,  # type: ignore[arg-type]
        clinic,
        customer_name="Ananya",
        customer_phone="+919820011111",
        session_key="morning",
        source="web",
        lead_id=lead_id,
        notes="Dental Consultation · Tue 08 Dec, 02:00 PM · Toothache",
    )
    tok, alert = await queue_svc.approve_token(
        db,  # type: ignore[arg-type]
        clinic,
        req.id,
        web_base_url="https://app.example.com",
    )
    assert tok.token_number == 1
    assert alert.people_ahead == 0
    assert len(db.messages) == 1
    approved_msg = db.messages[0]
    assert approved_msg.lead_id == lead_id
    assert "Token #1" in approved_msg.content
    assert "Morning OPD" in approved_msg.content
    assert "Dental Consultation" in approved_msg.content
    assert approved_msg.attachments is not None
    assert len(approved_msg.attachments) == 1
    card = approved_msg.attachments[0]
    assert card["type"] == "token"
    assert card["token_number"] == 1
    assert card["session_label"] == "Morning OPD"
    assert "Dental Consultation" in (card["appointment_info"] or "")
    assert card["people_ahead"] == 0
    assert card["url"] == "https://app.example.com/q/arogya?session=morning&phone=919820011111&from=web"

    # Advancing queue calls Token #1 -> sends "It's your turn" + token card to chat
    await queue_svc.advance_queue_next(
        db,  # type: ignore[arg-type]
        clinic,
        session_key="morning",
        web_base_url="https://app.example.com",
    )
    assert len(db.messages) == 2
    assert "It's your turn now" in db.messages[1].content
    assert db.messages[1].attachments is not None
    assert db.messages[1].attachments[0]["token_status"] == "called"

    # Declining / cancelling a pending token records a chat message
    req2 = await queue_svc.request_token(
        db,  # type: ignore[arg-type]
        clinic,
        customer_name="Ananya",
        customer_phone="+919820011111",
        session_key="morning",
        source="web",
        lead_id=lead_id,
    )
    await queue_svc.set_token_status(
        db,  # type: ignore[arg-type]
        clinic,
        req2.id,
        QueueTokenStatus.CANCELLED,
    )
    assert len(db.messages) == 3
    assert "could not be accepted" in db.messages[2].content


@pytest.mark.asyncio
async def test_orchestrator_cancel_booking_cancels_appointment_and_token() -> None:
    clinic = _make_clinic()
    lead = Lead(
        id=uuid.uuid4(),
        tenant_id=clinic.id,
        customer_phone="web_cancel_1",
        customer_name="Rohan",
        contact_phone="+919820012345",
        preferred_language="en",
        state=LeadState.BOOKED,
        proposed_slots=[],
    )
    tomorrow = (datetime.now(IST) + timedelta(days=1)).date()
    appt = Appointment(
        id=uuid.uuid4(),
        tenant_id=clinic.id,
        lead_id=lead.id,
        kind="booking",
        source="web",
        customer_name="Rohan",
        customer_phone="+919820012345",
        service_name="Consultation",
        start_time=datetime(tomorrow.year, tomorrow.month, tomorrow.day, 14, 0, tzinfo=IST),
        end_time=datetime(tomorrow.year, tomorrow.month, tomorrow.day, 14, 30, tzinfo=IST),
        status=AppointmentStatus.CONFIRMED,
    )
    tok = QueueToken(
        id=uuid.uuid4(),
        tenant_id=clinic.id,
        lead_id=lead.id,
        queue_date=tomorrow,
        session_key="morning",
        token_number=4,
        status=QueueTokenStatus.WAITING.value,
        source="web",
        customer_name="Rohan",
        customer_phone="+919820012345",
    )
    db = _QueueAndCalDB([clinic])
    db.appointments.append(appt)
    db.tokens.append(tok)

    class _FakeLLM:
        async def generate_structured(self, *, response_schema, user_prompt, **_kwargs):
            from app.services.llm_client import LLMResult

            if response_schema is RouterOutput:
                return LLMResult(
                    data=RouterOutput(
                        detected_language="en",
                        intent="reschedule_cancel",
                        sentiment="neutral",
                        target_agent="3_booking",
                        engagement_quality="genuine",
                    ),
                    provider="fake",
                    model="fake",
                    token_usage={},
                )
            if response_schema is BookingOutput:
                assert "active_appointment" in user_prompt
                return LLMResult(
                    data=BookingOutput(
                        action="cancel_booking",
                        draft_reply="Your Consultation appointment has been cancelled. Let me know if you want to rebook.",
                        next_state="QUALIFYING",
                    ),
                    provider="fake",
                    model="fake",
                    token_usage={},
                )
            return LLMResult(
                data=CriticOutput(
                    approved=True,
                    violation_type="none",
                    reason="ok",
                    should_escalate=False,
                ),
                provider="fake",
                model="fake",
                token_usage={},
            )

    res = await process_inbound_message(
        db,  # type: ignore[arg-type]
        tenant=clinic,
        lead=lead,
        message_text="Please cancel my appointment",
        recent_history=[],
        llm_client=_FakeLLM(),  # type: ignore[arg-type]
        chunk_retriever=lambda _db, _tid, _q: _async_empty(),  # type: ignore[arg-type]
    )
    assert res.lead_state == LeadState.QUALIFYING
    assert appt.status == AppointmentStatus.CANCELLED
    assert tok.status == QueueTokenStatus.CANCELLED.value
    assert "cancelled" in res.reply_text.lower()


def test_booking_hard_rules_preserve_requested_slot_and_guard_cancel() -> None:
    from app.agents.booking_agent import enforce_booking_hard_rules
    from app.agents.schemas import BookingInput, TimeSlot

    slot_10am = TimeSlot(start_iso="2026-12-08T10:00:00+05:30", end_iso="2026-12-08T10:30:00+05:30")
    slot_2pm = TimeSlot(start_iso="2026-12-08T14:00:00+05:30", end_iso="2026-12-08T14:30:00+05:30")

    # Requesting 2pm without contact info keeps 2pm at index 0 of newly_proposed_slots
    b_in = BookingInput(
        tenant_id=uuid.uuid4(),
        lead_id=uuid.uuid4(),
        detected_language="en",
        current_state="QUALIFYING",
        require_contact=True,
        proposed_slots=[slot_10am],
        available_slots=[slot_10am, slot_2pm],
        message_text="I want to book an appointment at 2 pm",
    )
    out = enforce_booking_hard_rules(
        b_in,
        BookingOutput(
            action="confirm_booking",
            draft_reply="2:00 PM is available!",
            selected_slot=slot_2pm,
            next_state="BOOKED",
        ),
    )
    assert out.action == "propose_slots"
    assert out.needs_contact is True
    assert out.newly_proposed_slots[0] == slot_2pm

    # cancel_booking without active_appointment downgrades to ask_details
    cancel_out = enforce_booking_hard_rules(
        b_in,
        BookingOutput(
            action="cancel_booking",
            draft_reply="Cancelled.",
            next_state="QUALIFYING",
        ),
    )
    assert cancel_out.action == "ask_details"
    assert cancel_out.next_state == "QUALIFYING"


async def _async_empty() -> list[Any]:
    return []


@pytest.mark.asyncio
async def test_request_public_token_blocks_duplicate_phone_and_allows_after_cancel() -> None:
    from fastapi import HTTPException
    from starlette.requests import Request
    from app.api.queue import PublicTokenRequestIn, request_public_token

    clinic = Tenant(
        id=uuid.uuid4(),
        business_name="Smile Dental",
        owner_name="Dr. Rao",
        owner_email="rao@smile.in",
        owner_whatsapp_phone="+919820000001",
        public_slug="smile-dental",
        timezone="Asia/Kolkata",
        booking_mode="token_queue",
        plan_status=PlanStatus.ACTIVE,
        queue_sessions=[
            {"key": "morning", "label": "Morning OPD", "start": "00:00", "end": "23:59", "max_tokens": 40}
        ],
    )
    tokens: list[QueueToken] = []

    class _DupQueueDB:
        def add(self, obj: object) -> None:
            if isinstance(obj, QueueToken):
                tokens.append(obj)

        async def flush(self) -> None:
            pass

        async def commit(self) -> None:
            pass

        async def execute(self, stmt: Any) -> _FakeResult:
            sql = str(stmt)
            if "FROM tenants" in sql:
                return _FakeResult([clinic], scalar_value=clinic)
            if "FROM queue_tokens" in sql:
                active = [
                    t
                    for t in tokens
                    if t.status
                    in {
                        QueueTokenStatus.PENDING_APPROVAL.value,
                        QueueTokenStatus.WAITING.value,
                        QueueTokenStatus.CALLED.value,
                    }
                ]
                return _FakeResult(active)
            return _FakeResult([])

    db = _DupQueueDB()
    req = Request({"type": "http", "headers": [], "client": ("127.0.0.1", 12345)})

    first = await request_public_token(
        "smile-dental",
        PublicTokenRequestIn(
            customer_name="Asha",
            customer_phone="9876543210",
            session_key="morning",
        ),
        req,
        db=db,  # type: ignore[arg-type]
    )
    assert first.status == QueueTokenStatus.PENDING_APPROVAL.value

    # Same phone formatted with +91 and spaces must be rejected with 409
    with pytest.raises(HTTPException) as exc_info:
        await request_public_token(
            "smile-dental",
            PublicTokenRequestIn(
                customer_name="Asha",
                customer_phone="+91 98765 43210",
                session_key="morning",
            ),
            req,
            db=db,  # type: ignore[arg-type]
        )
    assert exc_info.value.status_code == 409

    # Cancelling the existing token allows booking again
    tokens[0].status = QueueTokenStatus.CANCELLED.value
    second = await request_public_token(
        "smile-dental",
        PublicTokenRequestIn(
            customer_name="Asha",
            customer_phone="9876543210",
            session_key="morning",
        ),
        req,
        db=db,  # type: ignore[arg-type]
    )
    assert second.token_id != first.token_id


@pytest.mark.asyncio
async def test_book_public_token_blocks_duplicate_phone_across_sessions() -> None:
    from fastapi import HTTPException
    from starlette.background import BackgroundTasks
    from starlette.requests import Request
    from app.api.public_chat import PublicBookTokenRequest, book_public_token
    from app.core.auth import VisitorClaims
    from app.core.config import get_settings

    clinic = Tenant(
        id=uuid.uuid4(),
        business_name="Smile Dental",
        owner_name="Dr. Rao",
        owner_email="rao@smile.in",
        owner_whatsapp_phone="+919820000001",
        public_slug="smile-dental",
        timezone="Asia/Kolkata",
        booking_mode="token_queue",
        plan_status=PlanStatus.ACTIVE,
        queue_sessions=[
            {"key": "morning", "label": "Morning OPD", "start": "00:00", "end": "23:59", "max_tokens": 40}
        ],
    )
    existing_lead = Lead(
        id=uuid.uuid4(),
        tenant_id=clinic.id,
        customer_phone="web_visitor_1",
        customer_name="Riya",
        contact_phone="+919876500001",
        state=LeadState.BOOKED,
    )
    existing_appt = Appointment(
        id=uuid.uuid4(),
        tenant_id=clinic.id,
        lead_id=existing_lead.id,
        service_name="Consultation",
        start_time=datetime(2026, 12, 8, 14, 0, tzinfo=IST),
        end_time=datetime(2026, 12, 8, 14, 30, tzinfo=IST),
        status=AppointmentStatus.CONFIRMED,
    )

    class _DupApptDB:
        def add(self, _obj: object) -> None:
            pass

        async def flush(self) -> None:
            pass

        async def execute(self, stmt: Any) -> Any:
            sql = str(stmt)
            if "FROM tenants" in sql:
                return _FakeResult([clinic], scalar_value=clinic)
            if "FROM appointments JOIN leads" in sql:
                class _TupleRes:
                    def all(self) -> list[tuple[Appointment, Lead]]:
                        return [(existing_appt, existing_lead)]

                return _TupleRes()
            return _FakeResult([])

    req = Request({"type": "http", "headers": [], "client": ("127.0.0.1", 12345)})
    visitor = VisitorClaims(
        sub="web_visitor_2",
        tenant_id=clinic.id,
        visitor_id="web_visitor_2",
        slug="smile-dental",
        iat=0,
        exp=9999999999,
    )

    with pytest.raises(HTTPException) as exc_info:
        await book_public_token(
            "smile-dental",
            PublicBookTokenRequest(
                customer_name="Riya",
                customer_phone="9876500001",
                slot_start_iso="2026-12-08T14:00:00+05:30",
                slot_end_iso="2026-12-08T14:30:00+05:30",
                service_name="Consultation",
            ),
            req,
            BackgroundTasks(),
            visitor=visitor,
            db=_DupApptDB(),  # type: ignore[arg-type]
            settings=get_settings(),
            limiter=rate_limiter,
        )
    assert exc_info.value.status_code == 409


@pytest.mark.asyncio
async def test_queue_defaults_and_summary_are_business_neutral() -> None:
    from app.services.queue import DEFAULT_QUEUE_SESSIONS, summarize_queue_for_ai

    labels = [s["label"] for s in DEFAULT_QUEUE_SESSIONS]
    assert labels == ["Morning Session", "Evening Session"]

    tenant = Tenant(
        id=uuid.uuid4(),
        business_name="Wolf Motors",
        business_category="automotive",
        owner_name="Viraj",
        owner_email="viraj@wolfmotors.example",
        owner_whatsapp_phone="+919820000001",
        public_slug="wolf-motors",
        timezone="Asia/Kolkata",
        booking_mode="token_queue",
        plan_status=PlanStatus.ACTIVE,
        queue_sessions=[],
    )

    class _EmptyQueueDB:
        async def execute(self, _stmt: Any) -> Any:
            return _FakeResult([])

    summary = await summarize_queue_for_ai(_EmptyQueueDB(), tenant)  # type: ignore[arg-type]
    assert "Patients waiting" not in summary
    assert "Customers waiting: 0" in summary
    assert "min/customer" in summary


@pytest.mark.asyncio
async def test_public_queue_and_book_token_blocked_when_booking_disabled() -> None:
    from fastapi import BackgroundTasks, HTTPException
    from starlette.requests import Request

    from app.api.public_chat import PublicBookTokenRequest, book_public_token, get_public_rate_limiter
    from app.api.queue import PublicTokenRequestIn, get_public_queue, request_public_token
    from app.core.auth import VisitorClaims
    from app.core.config import get_settings

    tenant = Tenant(
        id=uuid.uuid4(),
        business_name="Wolf Motors",
        business_category="automotive",
        owner_name="Viraj",
        owner_email="viraj@wolfmotors.example",
        owner_whatsapp_phone="+919820000001",
        public_slug="wolf-motors",
        timezone="Asia/Kolkata",
        booking_enabled=False,
        booking_mode="token_queue",
        plan_status=PlanStatus.ACTIVE,
    )

    class _TenantOnlyDB:
        async def execute(self, _stmt: Any) -> Any:
            return _FakeResult([tenant], scalar_value=tenant)

    req = Request({"type": "http", "headers": [], "client": ("127.0.0.1", 12345)})

    with pytest.raises(HTTPException) as q_exc:
        await get_public_queue("wolf-motors", db=_TenantOnlyDB())  # type: ignore[arg-type]
    assert q_exc.value.status_code == 404

    with pytest.raises(HTTPException) as req_exc:
        await request_public_token(
            "wolf-motors",
            PublicTokenRequestIn(customer_name="Aman", customer_phone="9876543210"),
            req,
            db=_TenantOnlyDB(),  # type: ignore[arg-type]
        )
    assert req_exc.value.status_code == 404

    visitor = VisitorClaims(
        sub="web_visitor_1",
        tenant_id=tenant.id,
        visitor_id="web_visitor_1",
        slug="wolf-motors",
        iat=0,
        exp=9999999999,
    )
    with pytest.raises(HTTPException) as book_exc:
        await book_public_token(
            "wolf-motors",
            PublicBookTokenRequest(
                customer_name="Aman",
                customer_phone="9876543210",
                slot_start_iso="2026-12-08T14:00:00+05:30",
                slot_end_iso="2026-12-08T14:30:00+05:30",
                service_name="Detailing",
            ),
            req,
            BackgroundTasks(),
            visitor=visitor,
            db=_TenantOnlyDB(),  # type: ignore[arg-type]
            settings=get_settings(),
            limiter=get_public_rate_limiter(),
        )
    assert book_exc.value.status_code == 400


def test_register_request_accepts_booking_enabled_override() -> None:
    from app.api.auth import RegisterRequest
    from app.services.business_profile import apply_type_defaults

    payload = RegisterRequest(
        business_name="Wolf Motors",
        business_category="automotive",
        owner_name="Viraj",
        owner_email="viraj@wolfmotors.example",
        owner_whatsapp_phone="+919820000001",
        password="Password123!",
        business_type="services",
        booking_enabled=False,
    )
    assert payload.booking_enabled is False

    tenant = Tenant(
        id=uuid.uuid4(),
        business_name=payload.business_name,
        business_category=payload.business_category,
        owner_name=payload.owner_name,
        owner_email=payload.owner_email,
        owner_whatsapp_phone=payload.owner_whatsapp_phone,
        public_slug="wolf-motors",
    )
    apply_type_defaults(tenant, payload.business_type)
    if payload.booking_enabled is not None:
        tenant.booking_enabled = payload.booking_enabled
    assert tenant.booking_enabled is False


def test_tracker_link_and_appointment_notes_formatting() -> None:
    from app.services.queue import _tracker_link, format_appointment_notes

    tenant = Tenant(
        id=uuid.uuid4(),
        business_name="ZeroLeak",
        business_category="saas",
        owner_name="Viraj",
        owner_email="viraj@zeroleak.example",
        owner_whatsapp_phone="+919271924497",
        public_slug="zeroleak",
        timezone="Asia/Kolkata",
    )
    url = _tracker_link(
        tenant,
        "https://zeroleak-nu.vercel.app/",
        session_key="evening",
        phone="+91 92719 24497",
    )
    assert url == "https://zeroleak-nu.vercel.app/q/zeroleak?session=evening&phone=919271924497"

    formatted = format_appointment_notes(
        "30-Minute Onboarding Call · 2026-12-09T14:00:00+05:30",
        "Asia/Kolkata",
    )
    assert formatted == (
        "Service: 30-Minute Onboarding Call\n"
        "Date : Dec 9, 2026\n"
        "Time : 2:00 PM"
    )


def test_tracker_link_origin_and_whatsapp_chat_url() -> None:
    from app.services.queue import _tracker_link, build_whatsapp_chat_url

    tenant = _make_clinic(name="ZeroLeak", slug="zeroleak")
    tenant.owner_whatsapp_phone = "9271924497"
    tenant.whatsapp_display_phone = None

    wa_tracker = _tracker_link(
        tenant,
        "https://zeroleak-nu.vercel.app",
        session_key="morning",
        phone="+919820011111",
        source="whatsapp",
    )
    assert (
        wa_tracker
        == "https://zeroleak-nu.vercel.app/q/zeroleak?session=morning&phone=919820011111&from=whatsapp"
    )

    web_tracker = _tracker_link(
        tenant,
        "https://zeroleak-nu.vercel.app",
        session_key="morning",
        phone="9820011111",
        source="web",
    )
    assert (
        web_tracker
        == "https://zeroleak-nu.vercel.app/q/zeroleak?session=morning&phone=9820011111&from=web"
    )

    assert build_whatsapp_chat_url(tenant) == "https://wa.me/919271924497"
    tenant.whatsapp_display_phone = "+91 98200 12345"
    assert build_whatsapp_chat_url(tenant) == "https://wa.me/919820012345"


def test_public_queue_returns_whatsapp_chat_url_and_token_source() -> None:
    rate_limiter.reset()
    clinic = _make_clinic()
    clinic.whatsapp_display_phone = "+91 98200 12345"
    db = _QueueAndCalDB([clinic])
    tok = QueueToken(
        id=uuid.uuid4(),
        tenant_id=clinic.id,
        lead_id=None,
        queue_date=queue_svc.tenant_local_date(clinic),
        session_key="morning",
        token_number=1,
        status=QueueTokenStatus.WAITING.value,
        source="whatsapp",
        customer_name="Riya",
        customer_phone="+919820054321",
        notes=None,
    )
    db.tokens.append(tok)
    client = _client_for(db, clinic)

    res = client.get(f"/api/public/{clinic.public_slug}/queue?phone=9820054321")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["whatsapp_chat_url"] == "https://wa.me/919820012345"
    assert body["my_token"]["source"] == "whatsapp"


def test_smart_duration_wait_time_with_buffer_and_mixed_queue() -> None:
    rate_limiter.reset()
    clinic = _make_clinic()
    clinic.avg_token_minutes = 10
    db = _QueueAndCalDB([clinic])
    client = _client_for(db, clinic)

    # 1. Patient #1 books a 30 min call -> duration_minutes=30 -> contributes 30 + 10 = 40 min
    req1 = client.post(
        f"/api/public/{clinic.public_slug}/queue/request",
        json={
            "customer_name": "Aarav",
            "customer_phone": "9820001001",
            "session_key": "morning",
            "notes": "30 min call",
        },
    )
    assert req1.status_code == 201, req1.text
    tok1_id = req1.json()["token_id"]

    app1 = client.post(f"/api/desk/{clinic.id}/tokens/{tok1_id}/approve")
    assert app1.status_code == 200, app1.text
    assert app1.json()["token"]["duration_minutes"] == 30

    # Top-level queue est_wait_minutes for the next person joining = 40 min (30 + 10 buffer)
    pub_top = client.get(f"/api/public/{clinic.public_slug}/queue?session_key=morning")
    assert pub_top.status_code == 200
    assert pub_top.json()["est_wait_minutes"] == 40

    # 2. Patient #2 requests a standard walk-in/unbooked token -> no duration_minutes (falls back to 10 min)
    req2 = client.post(
        f"/api/public/{clinic.public_slug}/queue/request",
        json={
            "customer_name": "Bhavna",
            "customer_phone": "9820001002",
            "session_key": "morning",
        },
    )
    assert req2.status_code == 201, req2.text
    tok2_id = req2.json()["token_id"]

    app2 = client.post(f"/api/desk/{clinic.id}/tokens/{tok2_id}/approve")
    assert app2.status_code == 200, app2.text
    assert app2.json()["token"]["duration_minutes"] is None
    assert "~40 min wait" in app2.json()["alert"]["message_text"]

    # Patient #2's tracker shows 40 min wait (1 ahead: #1's 30 min + 10 min buffer)
    pub2 = client.get(f"/api/public/{clinic.public_slug}/queue?session_key=morning&phone=9820001002")
    assert pub2.status_code == 200
    assert pub2.json()["my_token"]["people_ahead"] == 1
    assert pub2.json()["my_token"]["est_wait_minutes"] == 40

    # 3. Patient #3 joins behind #1 (40 min) and #2 (10 min) -> 50 min wait
    req3 = client.post(
        f"/api/public/{clinic.public_slug}/queue/request",
        json={
            "customer_name": "Chetan",
            "customer_phone": "9820001003",
            "session_key": "morning",
        },
    )
    assert req3.status_code == 201, req3.text
    app3 = client.post(f"/api/desk/{clinic.id}/tokens/{req3.json()['token_id']}/approve")
    assert app3.status_code == 200, app3.text
    assert "~50 min wait" in app3.json()["alert"]["message_text"]

    pub3 = client.get(f"/api/public/{clinic.public_slug}/queue?session_key=morning&phone=9820001003")
    assert pub3.status_code == 200
    assert pub3.json()["my_token"]["people_ahead"] == 2
    assert pub3.json()["my_token"]["est_wait_minutes"] == 50

    # 4. Receptionist calls #1 via /queue/next -> #2 (1 ahead) alert still reflects ~40 min
    nxt = client.post(f"/api/desk/{clinic.id}/queue/next", json={"session_key": "morning"})
    assert nxt.status_code == 200, nxt.text
    alerts = {a["token_number"]: a for a in nxt.json()["alerts"]}
    assert 2 in alerts
    assert "~40 min" in alerts[2]["message_text"]



