"""Agent 5: Pre-Flight Critic Referee (docs/AGENTS_SPEC.md)."""

from __future__ import annotations

import json
import re

from app.agents.schemas import CriticInput, CriticOutput
from app.services.llm_client import LLMResult, MultiProviderLLMClient, get_llm_client

CRITIC_SYSTEM_PROMPT = """You are Agent 5 (Pre-Flight Critic) for a local service business WhatsApp assistant.
Your job is to audit `draft_reply` from Agent 2 or Agent 3 BEFORE it is sent to the customer.

STRICT AUDIT RULES:
1. ZERO UNVERIFIED PRICES: Every price/fee/amount mentioned in `draft_reply` MUST match a price explicitly written in `grounding_chunks`. If any price is invented, rounded, or missing from `grounding_chunks`, set `approved = false`, `violation_type = "unverified_price"`, and provide a crisp `correction_instruction`.
2. ZERO UNAUTHORIZED DISCOUNTS: Any promise or offer of a discount/concession/coupon NOT explicitly written in `grounding_chunks` MUST return `approved = false`, `violation_type = "unauthorized_discount"`, `should_escalate = true`.
3. ZERO UNVERIFIED TIMINGS: Business hours or durations stated in `draft_reply` must be supported by `grounding_chunks`. Otherwise `violation_type = "unverified_timing"`.
4. ZERO INVENTED SLOTS: For `source_agent == "3_booking"`, every proposed or confirmed appointment slot must match `available_slots`. Otherwise `violation_type = "invented_slot"`.
5. ZERO MEDICAL/LEGAL ADVICE: Do not allow diagnoses, prescriptions, or legal advice (`violation_type = "medical_legal_advice"`, `should_escalate = true`).
6. TONE & ANGER: Reply must be polite and calm; if customer is angry or draft is rude, flag `violation_type = "tone_or_anger"`, `should_escalate = true`.
7. If everything is grounded and safe, return `approved = true`, `violation_type = "none"`, `should_escalate = false`, `correction_instruction = null`.
"""

# Matches explicit currency amounts like ₹1,500, Rs. 500, Rs 1500, INR 1500, $50, USD 50
_PRICE_PATTERN = re.compile(
    r"(?:₹|rs\.?|inr|\$|usd)\s*([0-9][0-9,]*(?:\.[0-9]+)?)",
    flags=re.IGNORECASE,
)

# Matches explicit discount offers like "50% off", "20% discount", "flat 10% off"
_DISCOUNT_PATTERN = re.compile(
    r"\b([0-9]{1,2}\s*%\s*(?:off|discount)|flat\s+[0-9]+\s*%\s*(?:off|discount))\b",
    flags=re.IGNORECASE,
)

# Matches word-form & Hinglish discount/freebie offers without false-positiving on "feel free to ask"
_WORD_DISCOUNT_PATTERN = re.compile(
    r"\b(?:"
    r"free\s+(?:consultation|visit|trial|session|checkup|check-up|service|haircut|cleaning|demo)"
    r"|complimentary\s+(?:consultation|visit|session|service)"
    r"|no\s+charge|zero\s+fee"
    r"|(?:ten|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)\s*(?:%|percent)\s*(?:off|discount)"
    r"|(?:extra|special|flat|heavy)\s+discount"
    r"|chhoot|muft|free\s+mein"
    r")\b",
    flags=re.IGNORECASE,
)

# Conservative fast-path risk detectors (used ONLY to decide if LLM Critic can be skipped)
_RISK_CURRENCY_OR_TIMING_RE = re.compile(
    r"(?:₹|\$|rs\.?|inr|usd|rupee|price|cost|fee|charge|rate|hour|open|close|timing|slot|\bam\b|\bpm\b)",
    flags=re.IGNORECASE,
)
_RISK_CURRENCY_ONLY_RE = re.compile(
    r"(?:₹|\$|rs\.?|inr|usd|rupee|price|cost|fee|charge|rate|hour|open|close|timing|slot)",
    flags=re.IGNORECASE,
)
_RISK_DISCOUNT_WORD_RE = re.compile(
    r"\b(?:discount|off|free|complimentary|coupon|offer|chhoot|muft)\b",
    flags=re.IGNORECASE,
)
_RISK_ADVICE_RE = re.compile(
    r"(?:diagnos|prescrib|medicine|tablet|dosage|symptom|\blegal\b|lawsuit|\bsue\b)",
    flags=re.IGNORECASE,
)


def _normalize_number(num_str: str) -> str:
    cleaned = num_str.replace(",", "").strip()
    if "." in cleaned:
        cleaned = cleaned.rstrip("0").rstrip(".")
    return cleaned


def _extract_grounding_numbers(payload: CriticInput) -> set[str]:
    joined = "\n".join(c.content for c in payload.grounding_chunks)
    return {_normalize_number(m) for m in re.findall(r"[0-9][0-9,]*(?:\.[0-9]+)?", joined)}


def enforce_critic_hard_rules(payload: CriticInput, output: CriticOutput) -> CriticOutput:
    """Deterministically enforce zero-unverified-price and zero-unauthorized-discount rules."""
    grounding_text = "\n".join(c.content for c in payload.grounding_chunks).lower()
    grounding_numbers = _extract_grounding_numbers(payload)

    # 1. Deterministic unauthorized discount check (numeric % and word-form/Hinglish)
    for pattern in (_DISCOUNT_PATTERN, _WORD_DISCOUNT_PATTERN):
        for match in pattern.finditer(payload.draft_reply):
            phrase = match.group(0).lower()
            if phrase not in grounding_text:
                return CriticOutput(
                    approved=False,
                    violation_type="unauthorized_discount",
                    reason=f"Draft promises unverified discount '{match.group(0)}' not in knowledge base.",
                    should_escalate=True,
                    correction_instruction="Do not offer any discount. Escalate discount requests to the business owner.",
                )

    # 2. Deterministic unverified price check
    mentioned_prices = [_normalize_number(m.group(1)) for m in _PRICE_PATTERN.finditer(payload.draft_reply)]
    ungrounded_prices = [p for p in mentioned_prices if p and p not in grounding_numbers]
    if ungrounded_prices:
        return CriticOutput(
            approved=False,
            violation_type="unverified_price",
            reason=f"Draft contains unverified price(s) not present in grounding_chunks: {', '.join(ungrounded_prices)}.",
            should_escalate=False,
            correction_instruction=(
                f"Remove unverified price(s) ({', '.join(ungrounded_prices)}) and quote ONLY exact prices "
                "from retrieved knowledge chunks, or escalate if the price is missing."
            ),
        )

    # 3. Consistency enforcement on LLM output
    if output.violation_type == "unauthorized_discount":
        return output.model_copy(update={"approved": False, "should_escalate": True})

    if output.violation_type != "none" and output.approved:
        return output.model_copy(update={"approved": False})

    return output


def can_skip_llm_critic(
    payload: CriticInput,
    *,
    booking_action: str | None = None,
    has_quoted_prices: bool = False,
) -> bool:
    """Return True only when draft_reply is provably low-risk and deterministic checks suffice."""
    if has_quoted_prices:
        return False
    if booking_action in ("propose_slots", "confirm_booking"):
        return False

    draft = (payload.draft_reply or "").strip()
    if not draft:
        return False

    is_cancel = booking_action == "cancel_booking"
    if not is_cancel and re.search(r"\d", draft):
        return False

    currency_or_timing_re = _RISK_CURRENCY_ONLY_RE if is_cancel else _RISK_CURRENCY_OR_TIMING_RE
    if currency_or_timing_re.search(draft):
        return False
    if _RISK_DISCOUNT_WORD_RE.search(draft):
        return False
    if _RISK_ADVICE_RE.search(draft):
        return False

    return True


async def run_critic_agent(
    payload: CriticInput,
    *,
    llm_client: MultiProviderLLMClient | None = None,
) -> LLMResult[CriticOutput]:
    """Run Agent 5 (Pre-Flight Critic) on the fast model tier with deterministic guards."""
    client = llm_client or get_llm_client()
    user_prompt = json.dumps(
        payload.model_dump(mode="json", exclude_none=True),
        ensure_ascii=False,
        separators=(",", ":"),
    )

    result = await client.generate_structured(
        tier="fast",
        system_prompt=CRITIC_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_schema=CriticOutput,
        temperature=0.0,
    )
    enforced = enforce_critic_hard_rules(payload, result.data)
    return LLMResult(
        data=enforced,
        provider=result.provider,
        model=result.model,
        token_usage=result.token_usage,
    )
