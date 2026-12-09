"""Agent 1: Intake & Language Router (docs/AGENTS_SPEC.md)."""

from __future__ import annotations

import json

from app.agents.schemas import RouterInput, RouterOutput
from app.services.llm_client import LLMResult, MultiProviderLLMClient, get_llm_client

ESCALATION_INTENTS = frozenset({"discount_request", "complaint_anger", "human_request"})

ROUTER_SYSTEM_PROMPT = """You are Agent 1 (Intake & Language Router) for a local business WhatsApp assistant (the input has `business_type`: services, ecommerce, restaurant, retail or other).
Your job is ONLY to classify the customer's latest message into structured JSON. NEVER write a customer reply.

Rules:
1. Detect the customer's language:
   - "en" for English
   - "hi" for Hindi (Devanagari script)
   - "mr" for Marathi (Devanagari script)
   - "hinglish" for Hindi/Marathi written in Latin/Roman script (e.g., "kitna charge hai", "kal slot milega kya")
2. Classify intent accurately:
   - "faq_pricing": asking about services, prices, timings, address, or general FAQ
   - "booking_request": wants to book an appointment or asks for available slots
   - "slot_confirmation": confirming or picking a previously proposed time slot
   - "reschedule_cancel": asking to reschedule or cancel an existing booking
   - "greeting": simple hello/hi/namaste with no specific question yet
   - "discount_request": asking for a discount, coupon, lower price, bargain, or concession
   - "complaint_anger": expressing anger, complaint, refund demand, or bad experience
   - "human_request": explicitly asking to speak to the owner, doctor, manager, or human
   - "out_of_scope": unrelated spam or medical/legal advice request
3. Hard Escalation Rules:
   - If intent is "discount_request", "complaint_anger", or "human_request", OR sentiment is "angry":
     set requires_escalation = true, escalation_reason = brief reason, and target_agent = "escalate".
4. Routing Rules (when NOT escalating):
   - "booking_request", "slot_confirmation", "reschedule_cancel" -> target_agent = "3_booking"
   - "faq_pricing", "greeting", "out_of_scope" -> target_agent = "2_rag"
5. Extract extracted_service and extracted_date_time_text if mentioned, else null.
6. Set engagement_quality:
   - "genuine": asks about services, prices, availability, booking, location, hours; gives a name/phone; or answers a question the assistant just asked.
   - "chitchat": small talk, jokes, personal questions to the bot ("who are you", "are you a robot"), testing the bot, or unrelated topics with no business intent.
   - "spam": ads, gibberish, abuse, or repeated nonsense.
   When unsure, use "genuine". A plain greeting is "genuine".
7. Set asks_location = true when the customer asks where the business is, its address, directions or a map. Set asks_product = true when the customer asks about a specific product, item, menu dish, catalogue, or wants to see/buy something, or asks what the business sells or which product is popular, famous, best-selling or recommended.
8. If `booking_enabled` is false this business takes NO appointments: never use "booking_request", "slot_confirmation" or "reschedule_cancel"; treat such messages as "faq_pricing".
"""


GENUINE_INTENTS = frozenset(
    {"faq_pricing", "booking_request", "slot_confirmation", "reschedule_cancel", "greeting"}
)


def _force_genuine_on_business_intent(output: RouterOutput) -> RouterOutput:
    """A real customer is never blocked by one bad engagement label."""
    if output.engagement_quality != "genuine" and (
        output.intent in GENUINE_INTENTS or output.extracted_service
    ):
        return output.model_copy(update={"engagement_quality": "genuine"})
    return output


def enforce_router_hard_rules(output: RouterOutput, booking_enabled: bool = True) -> RouterOutput:
    """Deterministically enforce Agent 1 hard safety rules regardless of LLM output."""
    must_escalate = (
        output.requires_escalation
        or output.intent in ESCALATION_INTENTS
        or output.sentiment == "angry"
    )
    if must_escalate:
        reason = output.escalation_reason
        if not reason:
            if output.intent == "discount_request":
                reason = "Customer requested a discount."
            elif output.intent == "complaint_anger" or output.sentiment == "angry":
                reason = "Customer expressed anger or filed a complaint."
            elif output.intent == "human_request":
                reason = "Customer requested to speak with a human."
            else:
                reason = "Escalation required by router."
        return output.model_copy(
            update={
                "requires_escalation": True,
                "escalation_reason": reason,
                "target_agent": "escalate",
            }
        )

    output = _force_genuine_on_business_intent(output)

    # Ensure booking intents route to 3_booking and others to 2_rag
    if booking_enabled and output.intent in (
        "booking_request",
        "slot_confirmation",
        "reschedule_cancel",
    ):
        target = "3_booking"
    else:
        target = "2_rag"

    updates: dict = {}
    if not booking_enabled and output.intent in (
        "booking_request",
        "slot_confirmation",
        "reschedule_cancel",
    ):
        updates["intent"] = "faq_pricing"
    if output.target_agent != target:
        updates["target_agent"] = target
    return output.model_copy(update=updates) if updates else output


async def run_router_agent(
    payload: RouterInput,
    *,
    llm_client: MultiProviderLLMClient | None = None,
) -> LLMResult[RouterOutput]:
    """Run Agent 1 (Intake & Language Router) using the fast model tier."""
    client = llm_client or get_llm_client()
    user_prompt = json.dumps(
        payload.model_dump(mode="json", exclude_none=True),
        ensure_ascii=False,
        separators=(",", ":"),
    )

    result = await client.generate_structured(
        tier="fast",
        system_prompt=ROUTER_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_schema=RouterOutput,
        temperature=0.0,
    )
    enforced = enforce_router_hard_rules(result.data, payload.booking_enabled)
    return LLMResult(
        data=enforced,
        provider=result.provider,
        model=result.model,
        token_usage=result.token_usage,
    )
