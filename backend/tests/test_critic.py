"""Tests for Task 2.3: Agent 5 (Pre-Flight Critic) & Orchestrator Pipeline."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from app.agents.critic_agent import enforce_critic_hard_rules, run_critic_agent
from app.agents.schemas import (
    BookingOutput,
    CriticInput,
    CriticOutput,
    GroundingChunk,
    RagOutput,
    RetrievedChunk,
    RouterOutput,
    TimeSlot,
)
from app.core.models import (
    Appointment,
    AutomationMode,
    Lead,
    LeadState,
    MessageDirection,
    PlanStatus,
    Tenant,
)
from app.core.orchestrator import process_inbound_message
from app.core.state_machine import BillingInactiveError
from app.services.gcal import GoogleCalendarService
from app.services.llm_client import LLMResult


class _QueuedLLMClient:
    """Returns pre-configured structured responses in sequence."""

    def __init__(self, responses: list[Any]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def generate_structured(self, *, tier, system_prompt, user_prompt, response_schema, temperature=0.0):
        self.calls.append({"tier": tier, "schema": response_schema.__name__, "user_prompt": user_prompt})
        data = self._responses.pop(0)
        return LLMResult(data=data, provider="mock", model=f"mock-{tier}", token_usage={"total_tokens": 25})


class _FakeAsyncSession:
    def __init__(self) -> None:
        self.added: list[object] = []
        self.flushed = False

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        self.flushed = True

    async def execute(self, _stmt: object) -> object:
        """No local appointments: db_busy_intervals sees an empty result."""

        class _Empty:
            def scalars(self) -> "_Empty":
                return self

            def all(self) -> list[object]:
                return []

            def scalar_one_or_none(self) -> None:
                return None

        return _Empty()


def _make_tenant(*, plan_status: PlanStatus = PlanStatus.ACTIVE, mode: AutomationMode = AutomationMode.AUTOPILOT) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name="Glow Dental Clinic",
        owner_name="Dr. Mehta",
        owner_email="mehta@glowdental.in",
        owner_whatsapp_phone="+919820000001",
        timezone="Asia/Kolkata",
        gcal_calendar_id="primary",
        gcal_access_token="ya29.test-token",
        plan_tier="pro",
        automation_mode=mode,
        plan_status=plan_status,
    )


def _make_lead(tenant_id: uuid.UUID, *, state: LeadState = LeadState.NEW) -> Lead:
    return Lead(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        customer_phone="+919820012345",
        customer_name="Priya",
        state=state,
        proposed_slots=[],
    )


def test_critic_hard_rule_blocks_hallucinated_price_even_if_llm_approves() -> None:
    chunk = GroundingChunk(chunk_id=uuid.uuid4(), content="Teeth Scaling costs ₹1500.")
    payload = CriticInput(
        tenant_id=uuid.uuid4(),
        customer_message="How much is scaling?",
        draft_reply="Teeth Scaling costs ₹500 only!",
        source_agent="2_rag",
        grounding_chunks=[chunk],
    )
    naive_llm_out = CriticOutput(approved=True, violation_type="none", reason="Looks ok")

    enforced = enforce_critic_hard_rules(payload, naive_llm_out)
    assert enforced.approved is False
    assert enforced.violation_type == "unverified_price"
    assert "500" in enforced.reason


def test_critic_hard_rule_blocks_unauthorized_discount_and_escalates() -> None:
    chunk = GroundingChunk(chunk_id=uuid.uuid4(), content="Teeth Scaling costs ₹1500.")
    payload = CriticInput(
        tenant_id=uuid.uuid4(),
        customer_message="Give me 50% discount",
        draft_reply="Sure! We can give you 50% discount today.",
        source_agent="2_rag",
        grounding_chunks=[chunk],
    )
    naive_llm_out = CriticOutput(approved=True, violation_type="none", reason="Looks ok")

    enforced = enforce_critic_hard_rules(payload, naive_llm_out)
    assert enforced.approved is False
    assert enforced.violation_type == "unauthorized_discount"
    assert enforced.should_escalate is True


@pytest.mark.asyncio
async def test_orchestrator_escalates_on_50_percent_discount() -> None:
    tenant = _make_tenant()
    lead = _make_lead(tenant.id)
    db = _FakeAsyncSession()
    escalations: list[str] = []

    llm = _QueuedLLMClient(
        [
            RouterOutput(
                detected_language="en",
                intent="discount_request",
                sentiment="neutral",
                requires_escalation=True,
                escalation_reason="Customer asked for 50% discount.",
                target_agent="escalate",
            )
        ]
    )

    async def on_escalate(t: Tenant, l: Lead, reason: str) -> None:
        escalations.append(reason)

    res = await process_inbound_message(
        db,  # type: ignore[arg-type]
        tenant=tenant,
        lead=lead,
        message_text="Can you give me 50% discount?",
        llm_client=llm,  # type: ignore[arg-type]
        escalation_hook=on_escalate,
    )

    assert res.status == "escalated"
    assert res.lead_state == LeadState.ESCALATED
    assert lead.state == LeadState.ESCALATED
    assert len(escalations) == 1
    assert "50% discount" in escalations[0]


@pytest.mark.asyncio
async def test_orchestrator_retries_once_when_critic_blocks_hallucinated_price() -> None:
    tenant = _make_tenant(mode=AutomationMode.DRAFT)
    lead = _make_lead(tenant.id)
    db = _FakeAsyncSession()
    chunk_id = uuid.uuid4()

    async def fake_retriever(_db, _tid, _q):
        return [
            RetrievedChunk(
                chunk_id=chunk_id,
                source_label="rate_card.pdf",
                content="Teeth Scaling: ₹1500",
                similarity=0.95,
            )
        ]

    llm = _QueuedLLMClient(
        [
            # Agent 1 Router
            RouterOutput(
                detected_language="en",
                intent="faq_pricing",
                sentiment="neutral",
                extracted_service="Teeth Scaling",
                target_agent="2_rag",
            ),
            # Agent 2 Attempt 1 (hallucinated price ₹500)
            RagOutput(
                draft_reply="Teeth Scaling is ₹500.",
                cited_chunk_ids=[chunk_id],
                has_sufficient_context=True,
                suggested_next_state="QUALIFYING",
            ),
            # Agent 5 Critic Attempt 1 (even if LLM approved, hard rule catches ₹500!)
            CriticOutput(approved=True, violation_type="none", reason="ok"),
            # Agent 2 Attempt 2 (corrected to ₹1500)
            RagOutput(
                draft_reply="Teeth Scaling is ₹1500. Would you like to book an appointment?",
                cited_chunk_ids=[chunk_id],
                has_sufficient_context=True,
                suggested_next_state="QUALIFYING",
                should_offer_booking=True,
            ),
            # Agent 5 Critic Attempt 2 (approved!)
            CriticOutput(approved=True, violation_type="none", reason="Grounded price ₹1500."),
        ]
    )

    res = await process_inbound_message(
        db,  # type: ignore[arg-type]
        tenant=tenant,
        lead=lead,
        message_text="How much is Teeth Scaling?",
        llm_client=llm,  # type: ignore[arg-type]
        chunk_retriever=fake_retriever,
    )

    assert res.status == "replied"
    assert res.critic_verdict == "approved"
    assert res.retries_used == 1
    assert "1500" in (res.reply_text or "")
    assert lead.state == LeadState.QUALIFYING
    assert res.outbound_message is not None
    assert res.outbound_message.direction == MessageDirection.DRAFT


@pytest.mark.asyncio
async def test_orchestrator_escalates_after_second_critic_rejection() -> None:
    tenant = _make_tenant()
    lead = _make_lead(tenant.id)
    db = _FakeAsyncSession()
    chunk_id = uuid.uuid4()

    async def fake_retriever(_db, _tid, _q):
        return [
            RetrievedChunk(
                chunk_id=chunk_id,
                source_label="rate_card.pdf",
                content="Teeth Scaling: ₹1500",
                similarity=0.95,
            )
        ]

    llm = _QueuedLLMClient(
        [
            RouterOutput(
                detected_language="en",
                intent="faq_pricing",
                sentiment="neutral",
                target_agent="2_rag",
            ),
            RagOutput(draft_reply="Teeth Scaling is ₹999.", cited_chunk_ids=[chunk_id]),
            CriticOutput(approved=False, violation_type="unverified_price", reason="Wrong price"),
            RagOutput(draft_reply="Teeth Scaling is ₹888.", cited_chunk_ids=[chunk_id]),
            CriticOutput(approved=False, violation_type="unverified_price", reason="Still wrong"),
        ]
    )

    res = await process_inbound_message(
        db,  # type: ignore[arg-type]
        tenant=tenant,
        lead=lead,
        message_text="Price?",
        llm_client=llm,  # type: ignore[arg-type]
        chunk_retriever=fake_retriever,
    )

    assert res.status == "escalated"
    assert res.critic_verdict == "rejected"
    assert res.retries_used == 1
    assert lead.state == LeadState.ESCALATED


@pytest.mark.asyncio
async def test_orchestrator_books_gcal_only_after_critic_approves() -> None:
    tenant = _make_tenant()
    slot = TimeSlot(start_iso="2026-11-27T11:00:00+05:30", end_iso="2026-11-27T11:30:00+05:30")
    lead = _make_lead(tenant.id, state=LeadState.SLOT_PROPOSED)
    lead.proposed_slots = [slot.model_dump()]
    lead.interested_service = "Teeth Scaling"
    db = _FakeAsyncSession()
    chunk_id = uuid.uuid4()

    async def fake_retriever(_db, _tid, _q):
        return [
            RetrievedChunk(
                chunk_id=chunk_id,
                source_label="rate_card.pdf",
                content="Teeth Scaling: ₹1500",
                similarity=0.95,
            )
        ]

    def gcal_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/freeBusy"):
            return httpx.Response(200, json={"calendars": {"primary": {"busy": []}}})
        if request.url.path.endswith("/events"):
            return httpx.Response(200, json={"id": "evt_booked_999"})
        raise AssertionError(f"Unexpected path {request.url.path}")

    llm = _QueuedLLMClient(
        [
            RouterOutput(
                detected_language="en",
                intent="slot_confirmation",
                sentiment="positive",
                target_agent="3_booking",
            ),
            BookingOutput(
                action="confirm_booking",
                draft_reply="Your Teeth Scaling is confirmed for 11:00 AM (₹1500).",
                selected_slot=slot,
                service_name="Teeth Scaling",
                quoted_price=1500.0,
                cited_chunk_ids=[chunk_id],
                next_state="BOOKED",
            ),
            CriticOutput(approved=True, violation_type="none", reason="Verified slot and price."),
        ]
    )

    async with httpx.AsyncClient(transport=httpx.MockTransport(gcal_handler)) as http_client:
        gcal_svc = GoogleCalendarService(http_client=http_client)
        res = await process_inbound_message(
            db,  # type: ignore[arg-type]
            tenant=tenant,
            lead=lead,
            message_text="Yes, confirm 11 AM please",
            llm_client=llm,  # type: ignore[arg-type]
            gcal_service=gcal_svc,
            chunk_retriever=fake_retriever,
        )

    assert res.status == "replied"
    assert res.lead_state == LeadState.BOOKED
    assert isinstance(res.appointment, Appointment)
    assert res.appointment.gcal_event_id == "evt_booked_999"


@pytest.mark.asyncio
async def test_orchestrator_skips_paused_and_blocks_expired_billing() -> None:
    tenant = _make_tenant()
    escalated_lead = _make_lead(tenant.id, state=LeadState.ESCALATED)
    db = _FakeAsyncSession()

    res = await process_inbound_message(
        db,  # type: ignore[arg-type]
        tenant=tenant,
        lead=escalated_lead,
        message_text="Hello?",
    )
    assert res.status == "skipped_paused"
    assert res.reply_text is None

    expired_tenant = _make_tenant(plan_status=PlanStatus.EXPIRED)
    active_lead = _make_lead(expired_tenant.id, state=LeadState.NEW)
    with pytest.raises(BillingInactiveError):
        await process_inbound_message(
            db,  # type: ignore[arg-type]
            tenant=expired_tenant,
            lead=active_lead,
            message_text="Hi",
        )
