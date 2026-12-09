"""Tests for two-tier semantic answer cache, greeting fast-path, payload diet, and OpenAI-ready client."""

from __future__ import annotations

import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from test_critic import _FakeAsyncSession, _make_lead, _make_tenant, _QueuedLLMClient

from app.agents.booking_agent import enforce_booking_hard_rules, run_booking_agent
from app.agents.schemas import (
    BookingInput,
    BookingOutput,
    ChatTurn,
    CriticOutput,
    RagOutput,
    RetrievedChunk,
    RouterOutput,
    TimeSlot,
)
from app.core.config import Settings
from app.core.models import LeadState
from app.core.orchestrator import _trim_history, process_inbound_message
from app.services import answer_cache
from app.services.embeddings import get_embedding_service
from app.services.llm_client import MultiProviderLLMClient, reset_provider_health
from app.services.pricing import compute_cost_usd


@pytest.fixture(autouse=True)
def _clean_caches() -> None:
    answer_cache.clear()
    get_embedding_service()._query_cache.clear()
    yield
    answer_cache.clear()
    get_embedding_service()._query_cache.clear()


def _chunk(cid: uuid.UUID, content: str = "Haircut: ₹500. Keratin: ₹3000.") -> RetrievedChunk:
    return RetrievedChunk(chunk_id=cid, source_label="rate_card.pdf", content=content, similarity=0.95)


def _router(service: str | None = "Haircut") -> RouterOutput:
    return RouterOutput(
        detected_language="en",
        intent="faq_pricing",
        sentiment="neutral",
        target_agent="2_rag",
        extracted_service=service,
    )


def _rag(cid: uuid.UUID, text: str = "Haircut is **₹500**.") -> RagOutput:
    return RagOutput(draft_reply=text, cited_chunk_ids=[cid], has_sufficient_context=True)


@pytest.mark.asyncio
async def test_semantic_l1_cache_hits_paraphrased_question() -> None:
    tenant, cid = _make_tenant(), uuid.uuid4()
    chunks = [_chunk(cid)]
    svc = get_embedding_service()

    async def retriever(_db, _tid, q: str):
        # Seed normalized vectors with cosine similarity ~0.99
        if "how much" in q.lower():
            svc._query_cache[q.strip()] = [1.0, 0.0, 0.0]
        else:
            svc._query_cache[q.strip()] = [0.99, 0.14, 0.0]
        return chunks

    llm1 = _QueuedLLMClient([_router("Haircut"), _rag(cid), CriticOutput(approved=True, reason="ok")])
    r1 = await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=tenant,
        lead=_make_lead(tenant.id),
        message_text="How much is a haircut?",
        llm_client=llm1,  # type: ignore[arg-type]
        chunk_retriever=retriever,
    )
    assert len(llm1.calls) == 3

    llm2 = _QueuedLLMClient([_router("Haircut")])  # RAG & Critic LLM must be skipped
    r2 = await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=tenant,
        lead=_make_lead(tenant.id),
        message_text="What do you charge for haircut",
        llm_client=llm2,  # type: ignore[arg-type]
        chunk_retriever=retriever,
    )
    assert len(llm2.calls) == 1
    assert r2.reply_text == r1.reply_text
    assert r2.critic_verdict == "approved"


@pytest.mark.asyncio
async def test_semantic_cache_entity_guard_blocks_different_service() -> None:
    tenant, cid = _make_tenant(), uuid.uuid4()
    chunks = [_chunk(cid)]
    svc = get_embedding_service()

    async def retriever(_db, _tid, q: str):
        # Even with identical vector, different extracted_service must miss!
        svc._query_cache[q.strip()] = [1.0, 0.0, 0.0]
        return chunks

    await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=tenant,
        lead=_make_lead(tenant.id),
        message_text="Haircut price please",
        llm_client=_QueuedLLMClient([_router("Haircut"), _rag(cid), CriticOutput(approved=True, reason="ok")]),  # type: ignore[arg-type]
        chunk_retriever=retriever,
    )

    llm2 = _QueuedLLMClient(
        [_router("Keratin"), _rag(cid, "Keratin is **₹3000**."), CriticOutput(approved=True, reason="ok")]
    )
    r2 = await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=tenant,
        lead=_make_lead(tenant.id),
        message_text="Keratin treatment cost?",
        llm_client=llm2,  # type: ignore[arg-type]
        chunk_retriever=retriever,
    )
    assert len(llm2.calls) == 3
    assert "3000" in (r2.reply_text or "")


@pytest.mark.asyncio
async def test_self_contained_with_history_hits_cache_but_anaphora_misses() -> None:
    tenant, cid = _make_tenant(), uuid.uuid4()
    chunks = [_chunk(cid)]
    svc = get_embedding_service()

    async def retriever(_db, _tid, q: str):
        svc._query_cache[q.strip()] = [1.0, 0.0, 0.0]
        return chunks

    await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=tenant,
        lead=_make_lead(tenant.id),
        message_text="How much is a haircut?",
        llm_client=_QueuedLLMClient([_router("Haircut"), _rag(cid), CriticOutput(approved=True, reason="ok")]),  # type: ignore[arg-type]
        chunk_retriever=retriever,
    )

    greeting_history = [
        ChatTurn(role="customer", content="Hi"),
        ChatTurn(role="assistant", content="Hello! How can I help?"),
    ]
    llm_hit = _QueuedLLMClient([_router("Haircut")])
    r_hit = await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=tenant,
        lead=_make_lead(tenant.id),
        message_text="What is the price for a haircut?",
        recent_history=greeting_history,
        llm_client=llm_hit,  # type: ignore[arg-type]
        chunk_retriever=retriever,
    )
    assert len(llm_hit.calls) == 1
    assert "500" in (r_hit.reply_text or "")

    llm_miss = _QueuedLLMClient(
        [_router("Haircut"), _rag(cid), CriticOutput(approved=True, reason="ok")]
    )
    await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=tenant,
        lead=_make_lead(tenant.id),
        message_text="How much is that?",
        recent_history=greeting_history,
        llm_client=llm_miss,  # type: ignore[arg-type]
        chunk_retriever=retriever,
    )
    assert len(llm_miss.calls) == 3


@pytest.mark.asyncio
async def test_knowledge_change_invalidates_semantic_cache() -> None:
    tenant, cid = _make_tenant(), uuid.uuid4()
    svc = get_embedding_service()

    async def r_v1(_db, _tid, q: str):
        svc._query_cache[q.strip()] = [1.0, 0.0, 0.0]
        return [_chunk(cid, "Haircut: ₹500")]

    async def r_v2(_db, _tid, q: str):
        svc._query_cache[q.strip()] = [1.0, 0.0, 0.0]
        return [_chunk(cid, "Haircut: ₹650")]

    await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=tenant,
        lead=_make_lead(tenant.id),
        message_text="How much is a haircut?",
        llm_client=_QueuedLLMClient([_router("Haircut"), _rag(cid), CriticOutput(approved=True, reason="ok")]),  # type: ignore[arg-type]
        chunk_retriever=r_v1,
    )

    llm2 = _QueuedLLMClient(
        [_router("Haircut"), _rag(cid, "Haircut is **₹650**."), CriticOutput(approved=True, reason="ok")]
    )
    r2 = await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=tenant,
        lead=_make_lead(tenant.id),
        message_text="What is haircut rate",
        llm_client=llm2,  # type: ignore[arg-type]
        chunk_retriever=r_v2,
    )
    assert len(llm2.calls) == 3
    assert "650" in (r2.reply_text or "")


@pytest.mark.asyncio
async def test_greeting_and_ack_fast_path_uses_zero_llm_calls() -> None:
    tenant = _make_tenant()
    tenant.business_name = "Glow Salon"
    lead = _make_lead(tenant.id, state=LeadState.NEW)
    llm = _QueuedLLMClient([])

    r1 = await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=tenant,
        lead=lead,
        message_text="Hi",
        llm_client=llm,  # type: ignore[arg-type]
    )
    assert len(llm.calls) == 0
    assert r1.source_agent == "fast_path"
    assert r1.lead_state == LeadState.QUALIFYING
    assert "Glow Salon" in (r1.reply_text or "")

    r2 = await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=tenant,
        lead=lead,
        message_text="Thanks!",
        llm_client=llm,  # type: ignore[arg-type]
    )
    assert len(llm.calls) == 0
    assert r2.source_agent == "fast_path"

    no_book_tenant = _make_tenant()
    no_book_tenant.business_name = "Craft Shop"
    no_book_tenant.business_type = "ecommerce"
    no_book_tenant.booking_enabled = False
    r3 = await process_inbound_message(
        _FakeAsyncSession(),  # type: ignore[arg-type]
        tenant=no_book_tenant,
        lead=_make_lead(no_book_tenant.id, state=LeadState.NEW),
        message_text="Namaste",
        llm_client=llm,  # type: ignore[arg-type]
    )
    assert len(llm.calls) == 0
    assert "booking" not in (r3.reply_text or "").lower()


@pytest.mark.asyncio
async def test_openai_provider_ready_with_cached_tokens_and_default_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LLM_FALLBACK_ORDER", raising=False)
    monkeypatch.delenv("EMBEDDING_PROVIDER", raising=False)
    default_settings = Settings(_env_file=None)
    assert default_settings.llm_fallback_order == "openai,gemini,groq,openrouter"
    assert default_settings.embedding_provider == "openai"
    assert default_settings.openai_fast_model == "gpt-5-nano"
    assert default_settings.openai_reasoning_model == "gpt-5-mini"
    assert default_settings.openai_fast_reasoning_effort == "minimal"
    assert default_settings.openai_reasoning_effort == "low"

    openai_settings = Settings(
        llm_fallback_order="openai",
        openai_api_key="sk-test-123",
    )
    client = MultiProviderLLMClient(settings=openai_settings)

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": '{"detected_language":"en","intent":"faq_pricing","sentiment":"neutral","target_agent":"2_rag"}'
                }
            }
        ],
        "usage": {
            "prompt_tokens": 500,
            "completion_tokens": 40,
            "total_tokens": 540,
            "prompt_tokens_details": {"cached_tokens": 384},
        },
    }
    mock_http = MagicMock()
    mock_http.post = AsyncMock(return_value=mock_resp)

    with (
        patch("app.services.llm_client._shared_http", return_value=mock_http),
        patch("app.services.llm_client.record_usage", new=AsyncMock()),
    ):
        res = await client.generate_structured(
            tier="fast",
            system_prompt="Router prompt",
            user_prompt='{"message_text":"price?"}',
            response_schema=RouterOutput,
        )

    assert res.provider == "openai"
    assert res.model == "gpt-5-nano"
    assert res.token_usage["cached_tokens"] == 384
    sent_payload = mock_http.post.call_args.kwargs["json"]
    assert sent_payload["max_completion_tokens"] == openai_settings.openai_max_tokens
    assert sent_payload["reasoning_effort"] == "minimal"
    assert "temperature" not in sent_payload
    assert "max_tokens" not in sent_payload


def test_openai_2b_pricing_rates() -> None:
    nano_cost = compute_cost_usd(
        kind="llm",
        provider="openai",
        model="gpt-5-nano",
        prompt_tokens=1_000_000,
        completion_tokens=1_000_000,
    )
    assert nano_cost == Decimal("0.45")

    mini_cost = compute_cost_usd(
        kind="llm",
        provider="openai",
        model="gpt-5-mini",
        prompt_tokens=1_000_000,
        completion_tokens=1_000_000,
    )
    assert mini_cost == Decimal("2.25")

    emb_cost = compute_cost_usd(
        kind="embedding",
        provider="openai",
        model="text-embedding-3-small",
        prompt_tokens=1_000_000,
    )
    assert emb_cost == Decimal("0.02")


def test_trim_history_enforces_turn_and_char_caps() -> None:
    turns = [ChatTurn(role="customer", content=f"msg-{i}-" + ("x" * 200)) for i in range(6)]
    trimmed = _trim_history(turns, max_turns=3, max_chars=50)
    assert len(trimmed) == 3
    assert trimmed[0].content.startswith("msg-3-")
    assert all(len(t.content) <= 50 for t in trimmed)
    assert all(t.content.endswith("…") for t in trimmed)


def test_booking_ask_details_with_no_active_appointment_does_not_crash() -> None:
    payload = BookingInput(
        tenant_id=uuid.uuid4(),
        lead_id=uuid.uuid4(),
        current_state="QUALIFYING",
        detected_language="en",
        message_text="cancel my appointment",
        active_appointment=None,
    )
    out = BookingOutput(
        action="ask_details",
        draft_reply="I couldn't find an active appointment in this chat.",
        next_state="QUALIFYING",
    )
    enforced = enforce_booking_hard_rules(payload, out)
    assert enforced.action == "ask_details"
    assert enforced.next_state == "QUALIFYING"
    assert "active appointment" in enforced.draft_reply


@pytest.mark.asyncio
async def test_booking_agent_includes_exact_weekday_slot_labels() -> None:
    slot = TimeSlot(start_iso="2026-12-10T10:00:00+05:30", end_iso="2026-12-10T10:30:00+05:30")
    payload = BookingInput(
        tenant_id=uuid.uuid4(),
        lead_id=uuid.uuid4(),
        current_state="QUALIFYING",
        detected_language="en",
        message_text="book tomorrow",
        timezone="Asia/Kolkata",
        available_slots=[slot],
    )
    llm = _QueuedLLMClient(
        [
            BookingOutput(
                action="propose_slots",
                newly_proposed_slots=[slot],
                draft_reply="Thu, 10 Dec at 10:00 AM is available.",
                next_state="SLOT_PROPOSED",
            )
        ]
    )
    await run_booking_agent(payload, llm_client=llm)  # type: ignore[arg-type]
    assert len(llm.calls) == 1
    assert "Thu, 10 Dec, 10:00 AM - 10:30 AM" in llm.calls[0]["user_prompt"]


@pytest.mark.asyncio
async def test_llm_circuit_breaker_skips_404_and_cooled_down_models() -> None:
    reset_provider_health()
    try:
        settings = Settings(
            llm_fallback_order="groq",
            groq_api_key="gsk-test-123",
            groq_fast_model="dead-model",
            llm_circuit_breaker_seconds=60,
        )
        client = MultiProviderLLMClient(settings=settings)

        r404 = MagicMock(status_code=404, text='{"error":{"code":"model_not_found"}}')
        r503 = MagicMock(status_code=503, text='{"error":{"message":"503 UNAVAILABLE"}}')
        ok_resp = MagicMock(status_code=200)
        ok_resp.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": '{"detected_language":"en","intent":"faq_pricing","sentiment":"neutral","target_agent":"2_rag"}'
                    }
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        }
        mock_http = MagicMock()
        # Call 1: dead-model (404), openai/gpt-oss-20b (503), qwen/qwen3.8-27b (200)
        # Call 2: dead-model skipped, gpt-oss-20b skipped (cooldown), qwen/qwen3.8-27b (200)
        mock_http.post = AsyncMock(side_effect=[r404, r503, ok_resp, ok_resp])

        with (
            patch("app.services.llm_client._shared_http", return_value=mock_http),
            patch("app.services.llm_client.record_usage", new=AsyncMock()),
        ):
            res1 = await client.generate_structured(
                tier="fast",
                system_prompt="p",
                user_prompt="q",
                response_schema=RouterOutput,
            )
            res2 = await client.generate_structured(
                tier="fast",
                system_prompt="p",
                user_prompt="q",
                response_schema=RouterOutput,
            )

        assert res1.model == "qwen/qwen3.8-27b"
        assert res2.model == "qwen/qwen3.8-27b"
        assert mock_http.post.await_count == 4
    finally:
        reset_provider_health()
