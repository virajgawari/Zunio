"""Tests for Task 1.3: Agent 2 (Catalog & FAQ RAG) — 10 multilingual queries + tenant isolation."""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.agents.rag_agent import (
    enforce_rag_hard_rules,
    retrieve_tenant_chunks,
    run_rag_agent,
)
from app.agents.schemas import QuotedPrice, RagInput, RagOutput, RetrievedChunk
from app.core.models import KnowledgeChunk
from app.services.llm_client import LLMResult, MultiProviderLLMClient

TENANT_A = uuid.uuid4()
TENANT_B = uuid.uuid4()

CHUNK_PRICING = RetrievedChunk(
    chunk_id=uuid.uuid4(),
    source_label="Smile Dental Rate Card",
    content=(
        "Smile Dental Clinic — Pune\n"
        "Consultation: Rs. 500\n"
        "Dental Scaling & Polishing: Rs. 1200 (30 mins)\n"
        "Root Canal Treatment: Rs. 4500 (60 mins)\n"
        "Teeth Whitening: Rs. 3000 (45 mins)\n"
        "Timings: Mon-Sat 10:00 AM to 8:00 PM, Sunday Closed."
    ),
    similarity=0.93,
)

# 10 multilingual (English, Hindi, Marathi, Hinglish) pricing & FAQ test cases
MULTILINGUAL_CASES = [
    ("en", "How much is a Root Canal?", "Root Canal Treatment", 4500.0, "Root Canal Treatment is Rs. 4500 (60 mins). Would you like to book?"),
    ("en", "What are your clinic timings?", None, None, "We are open Mon-Sat 10:00 AM to 8:00 PM (Sunday Closed)."),
    ("en", "Price for teeth whitening?", "Teeth Whitening", 3000.0, "Teeth Whitening is Rs. 3000 (45 mins). Shall I check available slots?"),
    ("hi", "रूट कैनाल का कितना चार्ज है?", "Root Canal Treatment", 4500.0, "रूट कैनाल ट्रीटमेंट का शुल्क ₹4500 (60 मिनट) है। क्या आप अपॉइंटमेंट बुक करना चाहेंगे?"),
    ("hi", "क्लिनिक का समय क्या है?", None, None, "हमारा क्लिनिक सोमवार से शनिवार सुबह 10:00 से रात 8:00 बजे तक खुला रहता है (रविवार बंद)।"),
    ("hi", "दांत साफ कराने की फीस कितनी है?", "Dental Scaling & Polishing", 1200.0, "डेंटल स्केलिंग और पॉलिशिंग ₹1200 (30 मिनट) है। क्या हम स्लॉट बुक करें?"),
    ("mr", "रूट कॅनालचा खर्च किती आहे?", "Root Canal Treatment", 4500.0, "रूट कॅनाल ट्रीटमेंटची फी ₹4500 (60 मिनिटे) आहे. अपॉइंटमेंट बुक करायची का?"),
    ("mr", "कन्सल्टेशन फी किती आहे?", "Consultation", 500.0, "कन्सल्टेशन फी ₹500 आहे. तुम्हाला स्लॉट पाहायचा आहे का?"),
    ("mr", "क्लिनिक रविवारी उघडे असते का?", None, None, "नाही, क्लिनिक रविवारी बंद असते. सोमवार ते शनिवार सकाळी 10 ते रात्री 8 उघडे असते."),
    ("hinglish", "Teeth scaling aur polishing ka kitna price hai?", "Dental Scaling & Polishing", 1200.0, "Dental Scaling & Polishing Rs. 1200 (30 mins) hai. Kya aap appointment book karna chahenge?"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("lang", "query", "service", "expected_price", "reply"),
    MULTILINGUAL_CASES,
)
async def test_rag_10_multilingual_grounded_queries(
    lang: str,
    query: str,
    service: str | None,
    expected_price: float | None,
    reply: str,
) -> None:
    quoted = [QuotedPrice(service=service, amount=expected_price, currency="INR")] if (service and expected_price is not None) else []
    mock_client = AsyncMock(spec=MultiProviderLLMClient)
    mock_client.generate_structured.return_value = LLMResult(
        data=RagOutput(
            draft_reply=reply,
            cited_chunk_ids=[CHUNK_PRICING.chunk_id],
            quoted_prices=quoted,
            has_sufficient_context=True,
            suggested_next_state="QUALIFYING",
            should_offer_booking=expected_price is not None,
        ),
        provider="gemini",
        model="gemini-3.8-flash",
        token_usage={"total_tokens": 180},
    )

    payload = RagInput(
        tenant_id=TENANT_A,
        lead_id=uuid.uuid4(),
        detected_language=lang,  # type: ignore[arg-type]
        query_text=query,
        retrieved_chunks=[CHUNK_PRICING],
    )
    res = await run_rag_agent(payload, llm_client=mock_client)

    assert res.data.has_sufficient_context is True
    assert res.data.cited_chunk_ids == [CHUNK_PRICING.chunk_id]
    if expected_price is not None:
        assert len(res.data.quoted_prices) == 1
        assert res.data.quoted_prices[0].amount == expected_price
        assert str(int(expected_price)) in CHUNK_PRICING.content
    else:
        assert res.data.quoted_prices == []


@pytest.mark.asyncio
async def test_rag_escalates_with_zero_prices_when_no_chunks_retrieved() -> None:
    mock_client = AsyncMock(spec=MultiProviderLLMClient)
    payload = RagInput(
        tenant_id=TENANT_A,
        lead_id=uuid.uuid4(),
        detected_language="en",
        query_text="How much is a full dental implant?",
        retrieved_chunks=[],
    )
    res = await run_rag_agent(payload, llm_client=mock_client)

    assert res.data.has_sufficient_context is False
    assert res.data.suggested_next_state == "ESCALATED"
    assert res.data.quoted_prices == []
    mock_client.generate_structured.assert_not_awaited()


def test_enforce_rag_hard_rules_strips_fabricated_chunk_ids_and_ungrounded_prices() -> None:
    fake_chunk_id = uuid.uuid4()
    payload = RagInput(
        tenant_id=TENANT_A,
        lead_id=uuid.uuid4(),
        detected_language="en",
        query_text="Price for braces?",
        retrieved_chunks=[CHUNK_PRICING],
    )
    raw = RagOutput(
        draft_reply="Braces might be Rs. 25000, let me check.",
        cited_chunk_ids=[CHUNK_PRICING.chunk_id, fake_chunk_id],
        quoted_prices=[QuotedPrice(service="Braces", amount=25000.0, currency="INR")],
        has_sufficient_context=False,
        suggested_next_state="QUALIFYING",
        should_offer_booking=True,
    )
    enforced = enforce_rag_hard_rules(payload, raw)
    assert fake_chunk_id not in enforced.cited_chunk_ids
    assert enforced.quoted_prices == []
    assert enforced.suggested_next_state == "ESCALATED"
    assert enforced.should_offer_booking is False


@pytest.mark.asyncio
async def test_retrieve_tenant_chunks_enforces_strict_tenant_isolation() -> None:
    chunk_a = KnowledgeChunk(
        id=CHUNK_PRICING.chunk_id,
        tenant_id=TENANT_A,
        source_type="manual",
        source_label="Clinic A",
        content="Consultation: Rs. 500",
        metadata_={},
        embedding=[0.01] * 768,
        is_active=True,
    )

    captured_params: list[dict[str, object]] = []

    async def fake_execute(stmt: object) -> MagicMock:
        compiled = stmt.compile()  # type: ignore[attr-defined]
        captured_params.append(dict(compiled.params))
        res = MagicMock()
        res.all.return_value = [(chunk_a, 0.91)]
        return res

    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(side_effect=fake_execute)

    async def fake_embed(_q: str) -> list[float]:
        return [0.01] * 768

    chunks = await retrieve_tenant_chunks(
        mock_db,
        tenant_id=TENANT_A,
        query_text="Consultation fee?",
        query_embed_fn=fake_embed,
    )
    assert len(chunks) == 1
    assert chunks[0].chunk_id == CHUNK_PRICING.chunk_id
    assert TENANT_A in captured_params[0].values()
    assert TENANT_B not in captured_params[0].values()


def test_enforce_rag_hard_rules_booking_off_never_offers_booking() -> None:
    payload = RagInput(
        tenant_id=TENANT_A,
        lead_id=uuid.uuid4(),
        detected_language="en",
        query_text="Price for braces?",
        retrieved_chunks=[CHUNK_PRICING],
        booking_enabled=False,
    )
    raw = RagOutput(
        draft_reply="Braces cost what the price list says.",
        cited_chunk_ids=[CHUNK_PRICING.chunk_id],
        quoted_prices=[],
        has_sufficient_context=True,
        suggested_next_state="QUALIFYING",
        should_offer_booking=True,
    )
    assert enforce_rag_hard_rules(payload, raw).should_offer_booking is False
