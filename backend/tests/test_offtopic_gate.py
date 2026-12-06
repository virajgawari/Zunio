"""Off-topic gate: chit-chat / spam stops the AI and tells the person to contact the owner."""

from __future__ import annotations

import pytest

from app.agents.schemas import RouterOutput
from app.core.models import LeadState
from app.core.orchestrator import process_inbound_message
from tests.test_critic import _FakeAsyncSession, _make_lead, _make_tenant, _QueuedLLMClient


def _router(quality: str, intent: str = "out_of_scope") -> RouterOutput:
    return RouterOutput(
        detected_language="en",
        intent=intent,  # type: ignore[arg-type]
        sentiment="neutral",
        target_agent="2_rag",
        engagement_quality=quality,  # type: ignore[arg-type]
    )


async def _turn(tenant, lead, llm, text="haha who are you"):
    return await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=tenant,
        lead=lead,
        message_text=text,
        llm_client=llm,  # type: ignore[arg-type]
        chunk_retriever=_no_chunks,
    )


async def _no_chunks(db, tenant_id, query):
    return []


@pytest.mark.asyncio
async def test_spam_is_gated_immediately_and_then_silent() -> None:
    tenant = _make_tenant()
    lead = _make_lead(tenant.id)
    llm = _QueuedLLMClient([_router("spam")])
    res = await _turn(tenant, lead, llm)
    assert res.status == "escalated"
    assert tenant.owner_name in res.reply_text
    assert lead.state == LeadState.ESCALATED
    assert lead.escalation_reason.startswith("off_topic:")

    res2 = await _turn(tenant, lead, llm)
    assert res2.status == "skipped_paused"
    assert len(llm.calls) == 1


@pytest.mark.asyncio
async def test_chitchat_gates_only_after_limit_and_genuine_resets() -> None:
    tenant = _make_tenant()
    tenant.offtopic_limit = 2
    lead = _make_lead(tenant.id)
    lead.offtopic_count = 1
    llm = _QueuedLLMClient([_router("genuine", "greeting")])
    # genuine message resets the counter (pipeline then fails on empty queue; we only check the reset)
    await _turn(tenant, lead, llm)  # downstream agents have no queued output; irrelevant here
    assert not lead.offtopic_count
    assert not (lead.escalation_reason or "").startswith("off_topic:")

    lead.state = LeadState.QUALIFYING
    lead.escalation_reason = None
    lead.offtopic_count = 1
    res = await _turn(tenant, lead, _QueuedLLMClient([_router("chitchat")]))
    assert res.status == "escalated"
    assert lead.state == LeadState.ESCALATED


@pytest.mark.asyncio
async def test_gate_never_applies_to_booked_leads_or_when_disabled() -> None:
    tenant = _make_tenant()
    booked = _make_lead(tenant.id, state=LeadState.BOOKED)
    await _turn(tenant, booked, _QueuedLLMClient([_router("spam")]))
    assert not (booked.escalation_reason or "").startswith("off_topic:")
    assert not booked.offtopic_count

    tenant.offtopic_limit = 0
    lead = _make_lead(tenant.id)
    await _turn(tenant, lead, _QueuedLLMClient([_router("spam")]))
    assert not (lead.escalation_reason or "").startswith("off_topic:")
