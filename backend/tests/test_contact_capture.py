"""Tests for Task 7.2: contact capture before booking + owner email notifications."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.agents.booking_agent import CONTACT_REQUIRED_REPLY, enforce_booking_hard_rules
from app.agents.schemas import BookingInput, BookingOutput, TimeSlot
from app.core.config import Settings
from app.core.phone import effective_contact_phone, normalize_phone
from app.services.notify import (
    RESEND_API_URL,
    OwnerEmail,
    build_booking_email,
    build_escalation_email,
    email_configured,
    send_owner_email,
)

# --------------------------------------------------------------------------- phone


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("9820012345", "+919820012345"),
        ("98200 12345", "+919820012345"),
        ("098200-12345", "+919820012345"),
        ("919820012345", "+919820012345"),
        ("+91 98200 12345", "+919820012345"),
        ("0091 9820012345", "+919820012345"),
        ("+14155552671", "+14155552671"),
        ("12345", None),
        ("5820012345", None),
        ("abc", None),
        ("", None),
        (None, None),
        ("+12", None),
    ],
)
def test_normalize_phone(raw: str | None, expected: str | None) -> None:
    assert normalize_phone(raw) == expected


def test_effective_contact_phone_prefers_captured_contact() -> None:
    lead = SimpleNamespace(customer_phone="+919000000001", contact_phone="+919820012345")
    assert effective_contact_phone(lead) == "+919820012345"


def test_effective_contact_phone_falls_back_to_e164_session_key() -> None:
    lead = SimpleNamespace(customer_phone="+919000000001", contact_phone=None)
    assert effective_contact_phone(lead) == "+919000000001"


def test_effective_contact_phone_ignores_web_visitor_key() -> None:
    lead = SimpleNamespace(customer_phone="web_abc123", contact_phone=None)
    assert effective_contact_phone(lead) is None


def test_effective_contact_phone_accepts_whatsapp_digits_only_session_key() -> None:
    lead = SimpleNamespace(customer_phone="919271924497", contact_phone=None)
    assert effective_contact_phone(lead) == "+919271924497"


# --------------------------------------------------------------------------- contact gate

_SLOT = TimeSlot(start_iso="2026-12-10T10:00:00+05:30", end_iso="2026-12-10T10:30:00+05:30")


def _payload(**overrides: Any) -> BookingInput:
    base: dict[str, Any] = {
        "tenant_id": uuid.uuid4(),
        "lead_id": uuid.uuid4(),
        "detected_language": "en",
        "current_state": "SLOT_PROPOSED",
        "interested_service": "Haircut",
        "proposed_slots": [_SLOT],
        "message_text": "Book 10 AM",
    }
    base.update(overrides)
    return BookingInput(**base)


def _confirm(customer_name: str | None = None) -> BookingOutput:
    return BookingOutput(
        action="confirm_booking",
        draft_reply="Booked!",
        selected_slot=_SLOT,
        service_name="Haircut",
        customer_name=customer_name,
        next_state="BOOKED",
    )


def test_contact_gate_off_by_default() -> None:
    enforced = enforce_booking_hard_rules(_payload(), _confirm())
    assert enforced.action == "confirm_booking"
    assert enforced.next_state == "BOOKED"
    assert enforced.needs_contact is False


def test_contact_gate_blocks_when_phone_missing() -> None:
    enforced = enforce_booking_hard_rules(
        _payload(require_contact=True, customer_name="Asha"), _confirm()
    )
    assert enforced.action == "propose_slots"
    assert enforced.next_state == "SLOT_PROPOSED"
    assert enforced.selected_slot is None
    assert enforced.needs_contact is True
    assert enforced.newly_proposed_slots == [_SLOT]
    assert enforced.draft_reply == CONTACT_REQUIRED_REPLY["en"]


def test_contact_gate_blocks_when_name_missing() -> None:
    enforced = enforce_booking_hard_rules(
        _payload(require_contact=True, customer_contact_phone="+919820012345"), _confirm()
    )
    assert enforced.action == "propose_slots"
    assert enforced.needs_contact is True


def test_contact_gate_uses_language_specific_reply() -> None:
    enforced = enforce_booking_hard_rules(
        _payload(require_contact=True, detected_language="hinglish"), _confirm()
    )
    assert enforced.draft_reply == CONTACT_REQUIRED_REPLY["hinglish"]


def test_contact_gate_allows_booking_with_name_from_llm_output() -> None:
    enforced = enforce_booking_hard_rules(
        _payload(require_contact=True, customer_contact_phone="+919820012345"),
        _confirm(customer_name="Asha"),
    )
    assert enforced.action == "confirm_booking"
    assert enforced.next_state == "BOOKED"
    assert enforced.needs_contact is False


# --------------------------------------------------------------------------- notify


def _tenant() -> Any:
    return SimpleNamespace(
        business_name="Glow Salon", timezone="Asia/Kolkata", owner_email="owner@example.com"
    )


def _lead(**overrides: Any) -> Any:
    base = {
        "customer_name": "Asha",
        "customer_phone": "web_abc123",
        "contact_phone": "+919820012345",
        "interested_service": "Haircut",
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _appointment() -> Any:
    return SimpleNamespace(
        service_name="Haircut",
        start_time=datetime(2026, 12, 10, 4, 30, tzinfo=UTC),
        quoted_price=500,
        currency="INR",
        notes=None,
    )


def test_build_booking_email_contains_contact_and_local_time() -> None:
    email = build_booking_email(tenant=_tenant(), lead=_lead(), appointment=_appointment())
    assert email.to == "owner@example.com"
    assert "Haircut" in email.subject and "Asha" in email.subject
    assert "10:00 AM" in email.body
    assert "+919820012345" in email.body
    assert "INR 500" in email.body
    assert "web_abc123" not in email.body


def test_build_escalation_email_has_no_wa_link_and_truncates() -> None:
    email = build_escalation_email(
        tenant=_tenant(),
        lead=_lead(contact_phone=None),
        reason="Customer asked for a human",
        last_customer_message="x" * 400,
    )
    assert "wa.me" not in email.body
    assert "Mobile: Not provided" in email.body
    assert "Reason: Customer asked for a human" in email.body
    assert "x" * 297 + "..." in email.body
    assert "x" * 298 not in email.body


def test_email_configured() -> None:
    assert email_configured(Settings(resend_api_key="")) is False
    assert email_configured(Settings(resend_api_key="re_test")) is True


_EMAIL = OwnerEmail(to="owner@example.com", subject="Hi", body="Body")


async def test_send_owner_email_noop_without_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("must not call Resend without an API key")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ok = await send_owner_email(_EMAIL, settings=Settings(resend_api_key=""), http_client=client)
    assert ok is False


async def test_send_owner_email_posts_payload() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["json"] = request.read()
        return httpx.Response(200, json={"id": "email_1"})

    settings = Settings(resend_api_key="re_test", notify_from_email="bot@example.com")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ok = await send_owner_email(_EMAIL, settings=settings, http_client=client)
    assert ok is True
    assert seen["url"] == RESEND_API_URL
    assert seen["auth"] == "Bearer re_test"
    import json

    body = json.loads(seen["json"])
    assert body == {
        "from": "bot@example.com",
        "to": ["owner@example.com"],
        "subject": "Hi",
        "text": "Body",
    }


async def test_send_owner_email_fail_soft_on_http_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    settings = Settings(resend_api_key="re_test")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ok = await send_owner_email(_EMAIL, settings=settings, http_client=client)
    assert ok is False


async def test_send_owner_email_fail_soft_on_rejection() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"message": "invalid from"})

    settings = Settings(resend_api_key="re_test")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ok = await send_owner_email(_EMAIL, settings=settings, http_client=client)
    assert ok is False
