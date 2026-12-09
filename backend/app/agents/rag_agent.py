"""Agent 2: Catalog & FAQ RAG (docs/AGENTS_SPEC.md)."""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.schemas import RagInput, RagOutput, RetrievedChunk
from app.core.config import get_settings
from app.services.embeddings import embed_query
from app.services.ingestion import search_knowledge_chunks
from app.services.llm_client import LLMResult, MultiProviderLLMClient, get_llm_client

QueryEmbedFn = Callable[[str], Awaitable[list[float]]]

RAG_SYSTEM_PROMPT = """You are Agent 2 (Catalog & FAQ RAG) for a local business (see `business_type`) WhatsApp assistant.
Answer the customer's question concisely and warmly in their `detected_language`:
- "en": clear, polite English
- "hi": polite Hindi (Devanagari)
- "mr": polite Marathi (Devanagari)
- "hinglish": natural, polite Hinglish (Hindi in Latin script)

STRICT ZERO-HALLUCINATION RULES:
1. Use ONLY facts, prices, durations, addresses, and timings present in `retrieved_chunks`.
2. NEVER invent, estimate, round, or assume any price, discount, or timing not explicitly in `retrieved_chunks`.
3. Cite every chunk UUID you used in `cited_chunk_ids`.
4. List every price you mention in `quoted_prices` with exact service name, numeric amount, and currency.
5. If `retrieved_chunks` does NOT contain the requested price or fact:
   - Set `has_sufficient_context = false`
   - Leave `quoted_prices = []`
   - Set `suggested_next_state = "ESCALATED"`
   - Politely tell the customer you are checking with the business owner/team to confirm the exact detail.
   A chunk whose source_label starts with "product:" is a catalogue item and IS a valid price source.
6. PRICE PRIORITY: each chunk has a `source_label`. If a chunk from the business's own rate card or price list (a PDF, image, manual entry or owner message; NOT a website URL) gives a price for the requested service, quote ONLY that price. Never add, compare with, or mention generic price ranges from website/URL chunks (source_label starting with "http" or "www") for the same service; treat those as general reference only. Use a website price only when no own-source chunk covers that service.
7. If `booking_enabled` is true and the customer asked about a service or pricing and context IS sufficient, set `should_offer_booking = true` and gently ask if they would like to book an appointment.
8. If `booking_enabled` is false, NEVER offer or mention booking or appointments and always set `should_offer_booking = false`. For products, tell the customer the matching items are shown below your message.
9. NEVER write or invent URLs, links or addresses; product, link and map cards are attached automatically from the business's own data.
10. BESTSELLERS: never claim a product is the most popular, famous, best-selling or a favourite unless a retrieved chunk explicitly says so. If the customer asks for the popular/famous/best-selling product and no chunk says so, say honestly that you can't single out one bestseller, briefly name a few real items or categories from `retrieved_chunks`, tell them the items shown below are from the catalogue, and offer to help pick one by budget or occasion. Keep `has_sufficient_context = true` when the catalogue gives you items to show.
11. ALWAYS write times in 12-hour AM/PM clock format (e.g., "10:00 AM – 8:00 PM", "2:30 PM") — NEVER use 24-hour time (like "14:00" or "20:00").
12. Address the user naturally for this business — NEVER call them a "patient" unless the business is explicitly a medical or dental clinic.

FORMATTING & PRESENTATION:
- Keep replies warm, scannable, and concise (typically 2–5 lines unless the customer asks for a full menu/list).
- When listing 2 or more services, prices, or hours, use clean bullet points (e.g., `- **Service Name** — ₹500 (30 min)`).
- Put key facts (**service names**, **prices**, **timings**) in `**bold**` so customers can scan them at a glance.
- Separate the main answer and your closing follow-up/booking question with a blank line.
- Use tasteful, context-appropriate emojis (1–3 per message, never spammy) to make replies warm and scannable: e.g., 👋 for greetings, ✨ or 💰 for services & pricing, 🕒 for timings, 📍 for location, 📅 when offering booking, and 🙏 for polite handoffs.
"""


def enforce_rag_hard_rules(payload: RagInput, output: RagOutput) -> RagOutput:
    """Deterministically strip invalid citations and guard against ungrounded claims."""
    valid_ids = {chunk.chunk_id for chunk in payload.retrieved_chunks}
    filtered_citations = [cid for cid in output.cited_chunk_ids if cid in valid_ids]
    if not payload.booking_enabled and output.should_offer_booking:
        output = output.model_copy(update={"should_offer_booking": False})

    if not payload.retrieved_chunks or not output.has_sufficient_context:
        return output.model_copy(
            update={
                "has_sufficient_context": False,
                "cited_chunk_ids": filtered_citations,
                "quoted_prices": [],
                "suggested_next_state": "ESCALATED",
                "should_offer_booking": False,
            }
        )

    return output.model_copy(update={"cited_chunk_ids": filtered_citations})


async def retrieve_tenant_chunks(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    query_text: str,
    top_k: int = 5,
    query_embed_fn: QueryEmbedFn | None = None,
) -> list[RetrievedChunk]:
    """Embed query and retrieve top-k active knowledge chunks strictly scoped to tenant_id."""
    embedder = query_embed_fn or embed_query
    query_vec = await embedder(query_text)
    matches = await search_knowledge_chunks(
        db,
        tenant_id=tenant_id,
        query_embedding=query_vec,
        top_k=top_k,
    )
    chunks = [
        RetrievedChunk(
            chunk_id=chunk.id,
            source_label=chunk.source_label,
            content=chunk.content,
            similarity=round(similarity, 4),
            url=(getattr(chunk, "metadata_", None) or {}).get("url"),
        )
        for chunk, similarity in matches
    ]
    min_sim = get_settings().rag_min_similarity
    filtered = [c for c in chunks if c.similarity >= min_sim]
    return filtered if filtered else chunks


def product_to_chunk(product, similarity: float) -> RetrievedChunk:
    """Grounding entry for a catalogue product (`kind="product"`, label `product:<name>`)."""
    price = (
        f" Price: {product.currency or 'INR'} {float(product.price):g}."
        if product.price is not None
        else ""
    )
    return RetrievedChunk(
        chunk_id=product.id,
        source_label=f"product:{product.name}",
        content=f"{product.name}.{price} {product.description or ''}".strip(),
        similarity=round(similarity, 4),
        url=product.url,
        kind="product",
    )


async def retrieve_tenant_products(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    query_text: str,
    top_k: int = 5,
    query_embed_fn: QueryEmbedFn | None = None,
):
    """Top-k active products for the tenant as (Product, similarity), best first."""
    from app.services.product_extract import search_products

    embedder = query_embed_fn or embed_query
    query_vec = await embedder(query_text)
    return await search_products(db, tenant_id=tenant_id, query_embedding=query_vec, top_k=top_k)


async def run_rag_agent(
    payload: RagInput,
    *,
    critic_feedback: str | None = None,
    llm_client: MultiProviderLLMClient | None = None,
) -> LLMResult[RagOutput]:
    """Run Agent 2 (Catalog & FAQ RAG) using the reasoning model tier."""
    # Short-circuit safely if there are zero retrieved chunks
    if not payload.retrieved_chunks:
        fallback_replies = {
            "en": "Let me confirm this detail directly with our team and get right back to you.",
            "hi": "मैं यह जानकारी हमारी टीम से कन्फर्म करके आपको तुरंत बताता हूँ।",
            "mr": "मी ही माहिती आमच्या टीमकडून तपासून तुम्हाला लगेच कळवतो.",
            "hinglish": "Main yeh detail hamari team se confirm karke aapko turant batata hoon.",
        }
        return LLMResult(
            data=RagOutput(
                draft_reply=fallback_replies[payload.detected_language],
                cited_chunk_ids=[],
                quoted_prices=[],
                has_sufficient_context=False,
                suggested_next_state="ESCALATED",
                should_offer_booking=False,
            ),
            provider="deterministic",
            model="no-context-guard",
            token_usage={},
        )

    client = llm_client or get_llm_client()
    request_obj = payload.model_dump(mode="json", exclude_none=True)
    if critic_feedback:
        request_obj["critic_correction_instruction"] = critic_feedback

    user_prompt = json.dumps(request_obj, ensure_ascii=False, separators=(",", ":"))
    result = await client.generate_structured(
        tier="reasoning",
        system_prompt=RAG_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_schema=RagOutput,
        temperature=0.1,
    )
    enforced = enforce_rag_hard_rules(payload, result.data)
    return LLMResult(
        data=enforced,
        provider=result.provider,
        model=result.model,
        token_usage=result.token_usage,
    )
