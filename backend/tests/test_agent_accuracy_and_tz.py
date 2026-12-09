"""Regression tests for appointment timezone formatting, cancel clock guard, and Critic fast-path."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.agents.booking_agent import enforce_booking_hard_rules
from app.agents.critic_agent import can_skip_llm_critic, enforce_critic_hard_rules
from app.agents.schemas import (
    ActiveAppointmentSummary,
    BookingInput,
    BookingOutput,
    CriticInput,
    CriticOutput,
    GroundingChunk,
)
from app.core.orchestrator import _format_local_appointment_times


def test_format_local_appointment_times_converts_utc_to_ist() -> None:
    # 12:30 UTC == 18:00 (6:00 PM) Asia/Kolkata
    start_utc = datetime(2026, 12, 9, 12, 30, tzinfo=timezone.utc)
    end_utc = datetime(2026, 12, 9, 13, 0, tzinfo=timezone.utc)

    start_iso, end_iso, display_time = _format_local_appointment_times(
        start_utc, end_utc, "Asia/Kolkata"
    )

    assert "+05:30" in start_iso
    assert "T18:00:00+05:30" in start_iso
    assert "T18:30:00+05:30" in end_iso
    assert "6:00 PM" in display_time
    assert "12:30" not in display_time


def test_cancel_booking_fixes_mismatched_utc_clock_in_draft() -> None:
    tenant_id = uuid.uuid4()
    lead_id = uuid.uuid4()
    appt_id = uuid.uuid4()

    payload = BookingInput(
        tenant_id=tenant_id,
        lead_id=lead_id,
        detected_language="en",
        timezone="Asia/Kolkata",
        current_state="BOOKED",
        active_appointment=ActiveAppointmentSummary(
            id=appt_id,
            service_name="Haircut",
            start_iso="2026-12-09T18:00:00+05:30",
            end_iso="2026-12-09T18:30:00+05:30",
            status="confirmed",
            display_time="Wed, 9 Dec at 6:00 PM",
        ),
        message_text="cancel my 6pm appointment",
    )
    bad_llm_output = BookingOutput(
        action="cancel_booking",
        draft_reply="Your appointment for 12:30 PM is cancelled.",
        next_state="QUALIFYING",
    )

    enforced = enforce_booking_hard_rules(payload, bad_llm_output)
    assert enforced.action == "cancel_booking"
    assert "6:00 PM" in enforced.draft_reply
    assert "12:30 PM" not in enforced.draft_reply
    assert "Haircut" in enforced.draft_reply


def test_critic_blocks_word_form_discounts_without_false_positives() -> None:
    tenant_id = uuid.uuid4()
    chunk = GroundingChunk(chunk_id=uuid.uuid4(), content="Haircut is ₹500. Consultation is ₹300.")

    for bad_reply in (
        "Sure, we can give you a free consultation today!",
        "You get fifty percent off on your first visit.",
        "Aapko aaj chhoot mil jayegi.",
    ):
        critic_in = CriticInput(
            tenant_id=tenant_id,
            customer_message="Any discount?",
            draft_reply=bad_reply,
            source_agent="2_rag",
            grounding_chunks=[chunk],
        )
        res = enforce_critic_hard_rules(critic_in, CriticOutput(approved=True, reason="ok"))
        assert res.approved is False
        assert res.violation_type == "unauthorized_discount"
        assert res.should_escalate is True

    # Polite "feel free to ask" must NOT trigger false positive
    safe_in = CriticInput(
        tenant_id=tenant_id,
        customer_message="Thanks",
        draft_reply="You're welcome! Feel free to ask if you need anything else.",
        source_agent="2_rag",
        grounding_chunks=[chunk],
    )
    safe_res = enforce_critic_hard_rules(safe_in, CriticOutput(approved=True, reason="ok"))
    assert safe_res.approved is True


def test_can_skip_llm_critic_is_conservative() -> None:
    tenant_id = uuid.uuid4()

    # Low-risk ask_details with no numbers/prices/timings -> can skip
    low_risk = CriticInput(
        tenant_id=tenant_id,
        customer_message="I want to book",
        draft_reply="Sure! Which service would you like to book and what is your name?",
        source_agent="3_booking",
    )
    assert can_skip_llm_critic(low_risk, booking_action="ask_details") is True

    # Deterministic cancel_booking with 6:00 PM -> can skip
    cancel_in = CriticInput(
        tenant_id=tenant_id,
        customer_message="cancel it",
        draft_reply="Your **Haircut** appointment on **Wed, 9 Dec at 6:00 PM** has been cancelled.",
        source_agent="3_booking",
    )
    assert can_skip_llm_critic(cancel_in, booking_action="cancel_booking") is True

    # Anything with prices, slots, timings, or confirm_booking -> MUST run full LLM Critic
    with_price = CriticInput(
        tenant_id=tenant_id,
        customer_message="price?",
        draft_reply="A haircut costs ₹500.",
        source_agent="2_rag",
    )
    assert can_skip_llm_critic(with_price, has_quoted_prices=True) is False
    assert can_skip_llm_critic(low_risk, booking_action="propose_slots") is False
    assert can_skip_llm_critic(low_risk, booking_action="confirm_booking") is False
