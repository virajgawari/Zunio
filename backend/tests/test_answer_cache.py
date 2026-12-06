"""Answer cache: hit/miss, tenant isolation, knowledge-change invalidation, critic guard."""

from __future__ import annotations

import uuid

import pytest
from test_critic import _FakeAsyncSession, _make_lead, _make_tenant, _QueuedLLMClient

from app.agents.schemas import CriticOutput, RagOutput, RetrievedChunk, RouterOutput
from app.core.orchestrator import process_inbound_message
from app.services import answer_cache


@pytest.fixture(autouse=True)
def _clean_cache() -> None:
    answer_cache.clear()
    yield
    answer_cache.clear()


def _chunk(cid: uuid.UUID, content: str = "Teeth Scaling: ₹1500") -> RetrievedChunk:
    return RetrievedChunk(chunk_id=cid, source_label="rate_card.pdf", content=content, similarity=0.95)


def _router() -> RouterOutput:
    return RouterOutput(
        detected_language="en", intent="faq_pricing", sentiment="neutral", target_agent="2_rag"
    )


def _rag(cid: uuid.UUID, text: str = "Teeth Scaling is ₹1500.") -> RagOutput:
    return RagOutput(draft_reply=text, cited_chunk_ids=[cid], has_sufficient_context=True)


async def _ask(tenant, llm, chunks, text="How much is teeth scaling?"):
    async def retriever(_db, _tid, _q):
        return chunks

    return await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=tenant,
        lead=_make_lead(tenant.id),
        message_text=text,
        llm_client=llm,  # type: ignore[arg-type]
        chunk_retriever=retriever,
    )


@pytest.mark.asyncio
async def test_second_identical_question_skips_rag_and_critic_llm() -> None:
    tenant, cid = _make_tenant(), uuid.uuid4()
    llm1 = _QueuedLLMClient([_router(), _rag(cid), CriticOutput(approved=True, reason="ok")])
    r1 = await _ask(tenant, llm1, [_chunk(cid)])
    assert len(llm1.calls) == 3 and "1500" in (r1.reply_text or "")

    llm2 = _QueuedLLMClient([_router()])  # only the router may be called
    r2 = await _ask(tenant, llm2, [_chunk(cid)], text="how much is teeth scaling??")
    assert len(llm2.calls) == 1
    assert r2.reply_text == r1.reply_text and r2.critic_verdict == "approved"


@pytest.mark.asyncio
async def test_cache_is_tenant_isolated() -> None:
    t1, t2, cid = _make_tenant(), _make_tenant(), uuid.uuid4()
    await _ask(t1, _QueuedLLMClient([_router(), _rag(cid), CriticOutput(approved=True, reason="ok")]), [_chunk(cid)])
    llm = _QueuedLLMClient([_router(), _rag(cid), CriticOutput(approved=True, reason="ok")])
    await _ask(t2, llm, [_chunk(cid)])
    assert len(llm.calls) == 3  # miss for the other tenant


@pytest.mark.asyncio
async def test_knowledge_change_invalidates_cache() -> None:
    tenant, cid = _make_tenant(), uuid.uuid4()
    await _ask(tenant, _QueuedLLMClient([_router(), _rag(cid), CriticOutput(approved=True, reason="ok")]), [_chunk(cid)])
    new = _chunk(cid, "Teeth Scaling: ₹1800")
    llm = _QueuedLLMClient(
        [_router(), _rag(cid, "Teeth Scaling is ₹1800."), CriticOutput(approved=True, reason="ok")]
    )
    r = await _ask(tenant, llm, [new])
    assert len(llm.calls) == 3 and "1800" in (r.reply_text or "")


@pytest.mark.asyncio
async def test_stale_cached_price_is_caught_by_hard_rule() -> None:
    tenant, cid = _make_tenant(), uuid.uuid4()
    chunks = [_chunk(cid)]
    await _ask(tenant, _QueuedLLMClient([_router(), _rag(cid), CriticOutput(approved=True, reason="ok")]), chunks)
    # Poison the entry with a price absent from the grounding chunks.
    key = answer_cache.make_key(tenant.id, "en", "How much is teeth scaling?", chunks)
    answer_cache.put(key, _rag(cid, "Teeth Scaling is ₹999."))
    llm = _QueuedLLMClient([_router(), _rag(cid), CriticOutput(approved=True, reason="ok")])
    r = await _ask(tenant, llm, chunks)
    assert "1500" in (r.reply_text or "") and "999" not in (r.reply_text or "")


@pytest.mark.asyncio
async def test_booking_and_escalated_answers_are_never_cached() -> None:
    tenant, cid = _make_tenant(), uuid.uuid4()
    esc = RagOutput(
        draft_reply="Checking with the team.",
        has_sufficient_context=False,
        suggested_next_state="ESCALATED",
    )
    await _ask(tenant, _QueuedLLMClient([_router(), esc, CriticOutput(approved=True, reason="ok")]), [_chunk(cid)])
    assert answer_cache._store == {}
