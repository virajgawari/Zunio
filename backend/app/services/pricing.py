"""Single source of truth for what each external call costs (USD).

These are ESTIMATES used for the founder admin cost dashboard. Verify them against
each provider's current price list and edit here; cost is computed when an event is
recorded, so changing a price only affects events recorded afterwards.
"""

from __future__ import annotations

from decimal import Decimal

# (input USD per 1M tokens, output USD per 1M tokens), matched by model-name prefix.
# Longest matching prefix wins. Free-tier models are 0.
LLM_PRICES_PER_MILLION: dict[str, tuple[float, float]] = {
    "gpt-5-nano": (0.05, 0.40),
    "gpt-5-mini": (0.25, 2.00),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4.1-mini": (0.40, 1.60),
    "openai": (0.25, 2.00),
    "gemini-3.5-flash-lite": (0.10, 0.40),
    "gemini-3.8-flash": (0.30, 1.20),
    "gemini": (0.30, 1.20),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "qwen/": (0.30, 0.60),
    "groq": (0.30, 0.60),
}

# Used when a model isn't in the table: roughly the old blended $0.30 / 1M tokens.
FALLBACK_LLM_PRICE_PER_MILLION: tuple[float, float] = (0.30, 0.30)

EMBEDDING_USD_PER_MILLION_TOKENS = 0.15
OPENAI_EMBEDDING_USD_PER_MILLION_TOKENS = 0.02

# Flat per-unit costs. WhatsApp: blended utility-template estimate; customer-initiated
# replies inside the 24h window are free, so this is an upper bound. Email: Resend.
WHATSAPP_SEND_USD = 0.0
EMAIL_SEND_USD = 0.0004


def _llm_price(provider: str, model: str | None) -> tuple[float, float]:
    name = (model or "").lower()
    if provider == "openrouter" or name.endswith(":free"):
        return (0.0, 0.0)
    best: tuple[float, float] | None = None
    best_len = -1
    for prefix, price in LLM_PRICES_PER_MILLION.items():
        if (name.startswith(prefix) or provider == prefix) and len(prefix) > best_len:
            best, best_len = price, len(prefix)
    return best or FALLBACK_LLM_PRICE_PER_MILLION


def compute_cost_usd(
    *,
    kind: str,
    provider: str,
    model: str | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    units: int = 1,
) -> Decimal:
    """Cost of one external call, in USD."""
    if kind in ("llm", "ingestion"):
        in_price, out_price = _llm_price(provider, model)
        cost = (prompt_tokens * in_price + completion_tokens * out_price) / 1_000_000
    elif kind == "embedding":
        emb_price = (
            OPENAI_EMBEDDING_USD_PER_MILLION_TOKENS
            if provider == "openai"
            or (model or "").lower().startswith("text-embedding-3-small")
            else EMBEDDING_USD_PER_MILLION_TOKENS
        )
        cost = (prompt_tokens / 1_000_000) * emb_price
    elif kind == "whatsapp_send":
        cost = units * WHATSAPP_SEND_USD
    elif kind == "email":
        cost = units * EMAIL_SEND_USD
    else:
        cost = 0.0
    return Decimal(str(round(cost, 6)))
