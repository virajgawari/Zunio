"""Tests for Task 2.2: Google Calendar service & Agent 3 (Slot-Booking)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.agents.booking_agent import enforce_booking_hard_rules, run_booking_agent
from app.agents.schemas import BookingInput, BookingOutput, GroundingChunk, TimeSlot
from app.core.models import Appointment, AppointmentStatus, Lead, LeadState, PlanStatus, Tenant
from app.services.gcal import (
    BusyInterval,
    CalendarNotConnectedError,
    GoogleCalendarService,
    compute_available_slots,
)
from app.services.llm_client import LLMResult


class _FakeLLMClient:
    def __init__(self, output: BookingOutput) -> None:
        self._output = output
        self.last_user_prompt: str | None = None

    async def generate_structured(self, *, tier, system_prompt, user_prompt, response_schema, temperature=0.0):
        assert tier == "reasoning"
        self.last_user_prompt = user_prompt
        return LLMResult(data=self._output, provider="mock", model="mock-reasoning", token_usage={"total_tokens": 42})


class _FakeAsyncSession:
    def __init__(self) -> None:
        self.added: list[object] = []
        self.flushed = False

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        self.flushed = True


def _make_tenant(*, connected: bool = True, plan_tier: str = "pro") -> Tenant:
    return Tenant(
        plan_tier=plan_tier,
        id=uuid.uuid4(),
        business_name="Glow Dental Clinic",
        owner_name="Dr. Mehta",
        owner_email="mehta@glowdental.in",
        owner_whatsapp_phone="+919820000001",
        timezone="Asia/Kolkata",
        gcal_calendar_id="primary",
        gcal_access_token="ya29.test-token" if connected else None,
        working_hours={"fri": ["10:00", "12:00"]},
        plan_status=PlanStatus.ACTIVE,
    )


def _make_lead(tenant_id: uuid.UUID) -> Lead:
    return Lead(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        customer_phone="+919820012345",
        customer_name="Priya Sharma",
        state=LeadState.SLOT_PROPOSED,
        interested_service="Teeth Scaling",
    )


def test_compute_available_slots_excludes_busy_intervals() -> None:
    tz = ZoneInfo("Asia/Kolkata")
    # 2026-11-27 is a Friday
    start_from = datetime(2026, 11, 27, 9, 30, tzinfo=tz)
    busy = [
        BusyInterval(
            start=datetime(2026, 11, 27, 10, 30, tzinfo=tz),
            end=datetime(2026, 11, 27, 11, 0, tzinfo=tz),
        )
    ]

    slots = compute_available_slots(
        busy_intervals=busy,
        working_hours={"fri": ["10:00", "12:00"]},
        timezone="Asia/Kolkata",
        start_from=start_from,
        days_ahead=1,
        slot_duration_minutes=30,
        max_slots=6,
    )

    assert len(slots) == 3
    starts = [s.start_iso for s in slots]
    assert "2026-11-27T10:00:00+05:30" in starts
    assert "2026-11-27T10:30:00+05:30" not in starts  # busy
    assert "2026-11-27T11:00:00+05:30" in starts
    assert "2026-11-27T11:30:00+05:30" in starts


@pytest.mark.asyncio
async def test_gcal_freebusy_and_find_available_slots() -> None:
    captured_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        assert request.url.path == "/calendar/v3/freeBusy"
        assert request.headers["Authorization"] == "Bearer ya29.test-token"
        return httpx.Response(
            200,
            json={
                "calendars": {
                    "primary": {
                        "busy": [
                            {
                                "start": "2026-11-27T10:00:00+05:30",
                                "end": "2026-11-27T10:30:00+05:30",
                            }
                        ]
                    }
                }
            },
        )

    transport = httpx.MockTransport(handler)
    tenant = _make_tenant()
    tz = ZoneInfo("Asia/Kolkata")
    async with httpx.AsyncClient(transport=transport) as client:
        service = GoogleCalendarService(http_client=client)
        slots = await service.find_available_slots(
            tenant,
            start_from=datetime(2026, 11, 27, 9, 0, tzinfo=tz),
            days_ahead=1,
            slot_duration_minutes=30,
            max_slots=5,
        )

    assert len(captured_requests) == 1
    assert len(slots) == 3
    assert slots[0].start_iso == "2026-11-27T10:30:00+05:30"


@pytest.mark.asyncio
async def test_gcal_book_appointment_creates_event_and_persists_row() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/calendar/v3/calendars/primary/events"
        body = json.loads(request.content.decode("utf-8"))
        assert "Teeth Scaling" in body["summary"]
        assert body["start"]["dateTime"] == "2026-11-27T11:00:00+05:30"
        return httpx.Response(
            200,
            json={"id": "evt_gcal_12345", "htmlLink": "https://calendar.google.com/event?eid=123"},
        )

    tenant = _make_tenant()
    lead = _make_lead(tenant.id)
    fake_db = _FakeAsyncSession()
    slot = TimeSlot(
        start_iso="2026-11-27T11:00:00+05:30",
        end_iso="2026-11-27T11:30:00+05:30",
    )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = GoogleCalendarService(http_client=client)
        appt = await service.book_appointment(
            fake_db,  # type: ignore[arg-type]
            tenant=tenant,
            lead=lead,
            slot=slot,
            service_name="Teeth Scaling",
            quoted_price=1500.0,
            currency="INR",
        )

    assert fake_db.flushed is True
    assert len(fake_db.added) == 1
    assert isinstance(appt, Appointment)
    assert appt.tenant_id == tenant.id
    assert appt.lead_id == lead.id
    assert appt.gcal_event_id == "evt_gcal_12345"
    assert appt.service_name == "Teeth Scaling"
    assert appt.quoted_price == Decimal("1500.0")
    assert appt.status == AppointmentStatus.CONFIRMED


@pytest.mark.asyncio
async def test_gcal_raises_when_not_connected() -> None:
    tenant = _make_tenant(connected=False)
    service = GoogleCalendarService()
    with pytest.raises(CalendarNotConnectedError):
        await service.find_available_slots(tenant)


@pytest.mark.asyncio
async def test_booking_agent_proposes_valid_slots() -> None:
    chunk_id = uuid.uuid4()
    slot1 = TimeSlot(start_iso="2026-11-27T10:00:00+05:30", end_iso="2026-11-27T10:30:00+05:30")
    slot2 = TimeSlot(start_iso="2026-11-27T11:00:00+05:30", end_iso="2026-11-27T11:30:00+05:30")

    payload = BookingInput(
        tenant_id=uuid.uuid4(),
        lead_id=uuid.uuid4(),
        detected_language="en",
        current_state="QUALIFYING",
        interested_service="Teeth Scaling",
        available_slots=[slot1, slot2],
        service_chunks=[GroundingChunk(chunk_id=chunk_id, content="Teeth Scaling: Rs 1500 (30 min)")],
        message_text="Book me for Teeth Scaling tomorrow morning",
    )

    fake_out = BookingOutput(
        action="propose_slots",
        draft_reply="We have 10:00 AM and 11:00 AM available tomorrow. Which slot works for you?",
        newly_proposed_slots=[slot1, slot2],
        service_name="Teeth Scaling",
        quoted_price=1500.0,
        cited_chunk_ids=[chunk_id],
        next_state="SLOT_PROPOSED",
    )

    res = await run_booking_agent(payload, llm_client=_FakeLLMClient(fake_out))  # type: ignore[arg-type]
    assert res.data.action == "propose_slots"
    assert res.data.next_state == "SLOT_PROPOSED"
    assert len(res.data.newly_proposed_slots) == 2
    assert res.data.cited_chunk_ids == [chunk_id]


@pytest.mark.asyncio
async def test_booking_agent_confirms_proposed_slot() -> None:
    chunk_id = uuid.uuid4()
    slot1 = TimeSlot(start_iso="2026-11-27T10:00:00+05:30", end_iso="2026-11-27T10:30:00+05:30")

    payload = BookingInput(
        tenant_id=uuid.uuid4(),
        lead_id=uuid.uuid4(),
        detected_language="hinglish",
        current_state="SLOT_PROPOSED",
        customer_name="Rahul",
        interested_service="Teeth Scaling",
        proposed_slots=[slot1],
        service_chunks=[GroundingChunk(chunk_id=chunk_id, content="Teeth Scaling: Rs 1500")],
        message_text="Haan 10 baje wala book kar do",
    )

    fake_out = BookingOutput(
        action="confirm_booking",
        draft_reply="Aapka Teeth Scaling kal 10:00 AM ke liye confirm ho gaya hai, Rahul!",
        selected_slot=slot1,
        service_name="Teeth Scaling",
        quoted_price=1500.0,
        customer_name="Rahul",
        cited_chunk_ids=[chunk_id],
        next_state="BOOKED",
    )

    res = await run_booking_agent(payload, llm_client=_FakeLLMClient(fake_out))  # type: ignore[arg-type]
    assert res.data.action == "confirm_booking"
    assert res.data.next_state == "BOOKED"
    assert res.data.selected_slot == slot1


def test_enforce_booking_hard_rules_blocks_invented_slot() -> None:
    real_slot = TimeSlot(start_iso="2026-11-27T10:00:00+05:30", end_iso="2026-11-27T10:30:00+05:30")
    hallucinated_slot = TimeSlot(start_iso="2026-11-27T14:00:00+05:30", end_iso="2026-11-27T14:30:00+05:30")

    payload = BookingInput(
        tenant_id=uuid.uuid4(),
        lead_id=uuid.uuid4(),
        detected_language="en",
        current_state="SLOT_PROPOSED",
        available_slots=[real_slot],
        message_text="Book 2 PM",
    )

    hallucinated_output = BookingOutput(
        action="confirm_booking",
        draft_reply="Booked for 2 PM!",
        selected_slot=hallucinated_slot,
        next_state="BOOKED",
    )

    enforced = enforce_booking_hard_rules(payload, hallucinated_output)
    assert enforced.action == "propose_slots"
    assert enforced.next_state == "SLOT_PROPOSED"
    assert enforced.selected_slot is None
    assert enforced.newly_proposed_slots == [real_slot]


@pytest.mark.asyncio
async def test_downgraded_starter_tenant_treated_as_not_connected() -> None:
    tenant = _make_tenant(connected=True, plan_tier="starter")
    service = GoogleCalendarService()
    with pytest.raises(CalendarNotConnectedError):
        await service.find_available_slots(tenant)


def test_slot_window_reaches_late_afternoon() -> None:
    """Regression: a 6-slot cap hid 5 PM slots; the booking window must expose them."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.core.orchestrator import BOOKING_SLOT_WINDOW
    from app.services.gcal import compute_available_slots

    tz = ZoneInfo("Asia/Kolkata")
    slots = compute_available_slots(
        busy_intervals=[],
        working_hours={"mon": ["10:00", "19:00"], "tue": ["10:00", "19:00"]},
        timezone="Asia/Kolkata",
        start_from=datetime(2026, 12, 7, 9, 0, tzinfo=tz),
        days_ahead=1,
        slot_duration_minutes=30,
        max_slots=BOOKING_SLOT_WINDOW,
    )
    assert any("T17:00" in s.start_iso for s in slots)
