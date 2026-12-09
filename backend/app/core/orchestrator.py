"""Deterministic Multi-Agent Orchestrator Pipeline (Agents 1 -> 2/3 -> 5)."""

from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.booking_agent import run_booking_agent
from app.agents.critic_agent import (
    can_skip_llm_critic,
    enforce_critic_hard_rules,
    run_critic_agent,
)
from app.agents.rag_agent import (
    product_to_chunk,
    retrieve_tenant_chunks,
    retrieve_tenant_products,
    run_rag_agent,
)
from app.agents.router_agent import run_router_agent
from app.agents.schemas import (
    ActiveAppointmentSummary,
    BookingInput,
    BookingOutput,
    ChatAttachment,
    ChatTurn,
    CriticInput,
    CriticOutput,
    GroundingChunk,
    LanguageCode,
    RagInput,
    RagOutput,
    RetrievedChunk,
    RouterInput,
    RouterOutput,
    ServiceIntakeRule,
    TimeSlot,
)
from app.core.config import get_settings
from app.core.models import (
    Appointment,
    AppointmentStatus,
    AutomationMode,
    Lead,
    LeadState,
    Message,
    MessageDirection,
    QueueToken,
    QueueTokenStatus,
    Tenant,
)
from app.core.phone import effective_contact_phone
from app.core.rate_limit import reply_allowance_ok
from app.core.state_machine import assert_billing_active, is_ai_paused, transition_lead
from app.services.gcal import (
    CalendarNotConnectedError,
    GoogleCalendarService,
    _parse_iso,
    book_local_appointment,
    find_duplicate_appointment_for_phone,
    find_local_available_slots,
    resolve_service_duration,
)
from app.services import answer_cache
from app.services.embeddings import get_cached_query_embedding
from app.services.attachments import build_attachments
from app.services.business_profile import booking_on, location_point, products_on
from app.services.queue import (
    _build_token_card,
    _tracker_link,
    format_iso_date_time,
    request_token,
    resolve_active_session,
    slot_duration_minutes,
    summarize_queue_for_ai,
)
from app.services.llm_client import MultiProviderLLMClient
from app.services.usage import usage_context

ChunkRetrieverFn = Callable[[AsyncSession, uuid.UUID, str], Awaitable[list[RetrievedChunk]]]
EscalationHookFn = Callable[[Tenant, Lead, str], Awaitable[None]]

ESCALATION_HANDOVER_REPLIES: dict[LanguageCode, str] = {
    "en": "I have passed your request to our team. They will contact you shortly!",
    "hi": "मैंने आपकी बात हमारी टीम तक पहुँचा दी है। वे जल्द ही आपसे संपर्क करेंगे!",
    "mr": "मी तुमचा संदेश आमच्या टीमकडे पाठवला आहे. ते लवकरच तुमच्याशी संपर्क साधतील!",
    "hinglish": "Maine aapki baat hamari team ko forward kar di hai. Woh aapse jaldi hi contact karenge!",
}

OFFTOPIC_REASON_PREFIX = "off_topic:"

OFFTOPIC_HANDOVER_REPLIES: dict[LanguageCode, str] = {
    "en": "I can only help with questions about our business. For anything else, please contact {owner} directly.",
    "hi": "मैं केवल हमारे बिज़नेस से जुड़े सवालों में मदद कर सकता हूँ। बाकी किसी भी बात के लिए कृपया {owner} से सीधे संपर्क करें।",
    "mr": "मी फक्त आमच्या व्यवसायाबद्दलच्या प्रश्नांमध्ये मदत करू शकतो. इतर कोणत्याही गोष्टीसाठी कृपया {owner} यांच्याशी थेट संपर्क साधा.",
    "hinglish": "Main sirf hamare business ke sawalon mein madad kar sakta hoon. Baaki kisi bhi baat ke liye kripya {owner} se seedhe contact karein.",
}


QUOTA_AGENT_NAME = "quota"
QUOTA_HANDOVER_REPLIES: dict[str, str] = {
    "en": "Our assistant is unavailable right now. Please contact {owner} directly and they will help you.",
    "hi": "हमारा असिस्टेंट अभी उपलब्ध नहीं है। कृपया {owner} से सीधे संपर्क करें, वे आपकी मदद करेंगे।",
    "mr": "आमचा असिस्टंट सध्या उपलब्ध नाही. कृपया {owner} यांच्याशी थेट संपर्क साधा, ते तुम्हाला मदत करतील.",
    "hinglish": "Hamara assistant abhi available nahi hai. Kripya {owner} se seedhe contact karein, woh aapki madad karenge.",
}


def _build_pending_approval_reply(
    language: str,
    *,
    service_name: str,
    business_name: str,
    date_str: str | None,
    time_str: str | None,
) -> str:
    """Build a deterministic reply for token/approval requests without claiming the slot is booked."""
    lang = language if language in ("en", "hi", "mr", "hinglish") else "en"
    if lang == "hi":
        header = f"⏳ **{business_name}** में **{service_name}** के लिए आपका अनुरोध मंज़ूरी (approval) के लिए भेज दिया गया है।"
        footer = "🎟️ रिसेप्शन द्वारा मंज़ूरी मिलने के बाद आपको आपका टोकन मिल जाएगा।"
    elif lang == "mr":
        header = f"⏳ **{business_name}** येथे **{service_name}** साठी तुमची विनंती मंजुरीसाठी (approval) पाठवली आहे."
        footer = "🎟️ रिसेप्शनने मंजुरी दिल्यानंतर तुम्हाला तुमचा टोकन मिळेल."
    elif lang == "hinglish":
        header = f"⏳ **{business_name}** mein **{service_name}** ke liye aapki request approval ke liye bhej di gayi hai."
        footer = "🎟️ Reception ke approve karne ke baad aapko aapka token mil jayega."
    else:
        header = f"⏳ Your request for **{service_name}** has been sent to **{business_name}** for approval."
        footer = "🎟️ You will receive your token once reception approves your request."

    lines = [header]
    if date_str and time_str:
        lines.append(f"📅 Date : {date_str}")
        lines.append(f"🕒 Time : {time_str}")
    lines.append("")
    lines.append(footer)
    return "\n".join(lines)


NO_CONTEXT_CONTINUE_REPLIES: dict[LanguageCode, str] = {
    "en": (
        "I don't have enough information to answer that accurately. "
        "Please contact {contact} directly for this detail. "
        "If you have any other questions, feel free to ask — I'm happy to help!"
    ),
    "hi": (
        "मेरे पास इस सवाल का सही जवाब देने के लिए पर्याप्त जानकारी नहीं है। "
        "कृपया इस जानकारी के लिए सीधे {contact} से संपर्क करें। "
        "अगर आपका कोई और सवाल है, तो बेझिझक पूछें — मैं मदद के लिए यहाँ हूँ!"
    ),
    "mr": (
        "या प्रश्नाचे अचूक उत्तर देण्यासाठी माझ्याकडे पुरेशी माहिती नाही। "
        "कृपया या तपशीलासाठी थेट {contact} यांच्याशी संपर्क साधा। "
        "तुमचा इतर कोणताही प्रश्न असल्यास नक्की विचारा — मी मदत करायला तयार आहे!"
    ),
    "hinglish": (
        "Mere paas is sawal ka sahi jawab dene ke liye kaafi information nahi hai. "
        "Kripya is detail ke liye seedhe {contact} se contact karein. "
        "Agar aapka koi aur sawal hai toh zaroor poochein — main madad kar sakta hoon!"
    ),
}


def _fallback_contact_label(tenant: Tenant) -> str:
    name = (
        (getattr(tenant, "escalation_contact_name", None) or "").strip()
        or (tenant.owner_name or "").strip()
        or "the business owner"
    )
    phone = (
        (getattr(tenant, "escalation_contact_phone", None) or "").strip()
        or (tenant.owner_whatsapp_phone or "").strip()
    )
    email = (getattr(tenant, "escalation_contact_email", None) or "").strip()
    details = [p for p in (phone, email) if p]
    if details:
        return f"{name} ({', '.join(details)})"
    return name


def _owner_label(tenant: Tenant) -> str:
    return _fallback_contact_label(tenant)


def _no_context_continue_reply(tenant: Tenant, language: LanguageCode) -> str:
    return NO_CONTEXT_CONTINUE_REPLIES[language].format(contact=_fallback_contact_label(tenant))


def _offtopic_reply(tenant: Tenant, language: LanguageCode) -> str:
    return OFFTOPIC_HANDOVER_REPLIES[language].format(owner=_owner_label(tenant))


def _update_offtopic_strikes(tenant: Tenant, lead: Lead, router_out: RouterOutput) -> bool:
    """Track consecutive non-genuine messages; return True when the lead must be gated."""
    quality = router_out.engagement_quality
    if quality == "genuine":
        lead.offtopic_count = 0
        return False
    # Real customers (booked, mid-booking, or already interested in a service) are never gated.
    if lead.state in (LeadState.BOOKED, LeadState.SLOT_PROPOSED) or lead.interested_service:
        return False
    limit = getattr(tenant, "offtopic_limit", None)
    limit = 3 if limit is None else limit
    if limit <= 0:
        return False
    lead.offtopic_count = (lead.offtopic_count or 0) + 1
    return quality == "spam" or lead.offtopic_count >= limit


@dataclass(slots=True)
class OrchestratorResult:
    status: Literal["replied", "escalated", "skipped_paused"]
    reply_text: str | None
    lead_state: LeadState
    critic_verdict: Literal["approved", "rejected", "skipped"]
    source_agent: str | None = None
    router_output: RouterOutput | None = None
    critic_output: CriticOutput | None = None
    outbound_message: Message | None = None
    appointment: Appointment | None = None
    needs_contact: bool = False
    attachments: list = field(default_factory=list)
    retries_used: int = 0
    token_usage: dict[str, int] = field(default_factory=dict)


def _merge_usage(acc: dict[str, int], addition: dict[str, int]) -> None:
    for key, val in addition.items():
        acc[key] = acc.get(key, 0) + int(val)


def _trim_history(
    history: list[ChatTurn], *, max_turns: int, max_chars: int
) -> list[ChatTurn]:
    if not history or max_turns <= 0:
        return []
    trimmed: list[ChatTurn] = []
    for turn in history[-max_turns:]:
        content = (turn.content or "").strip()
        if len(content) > max_chars:
            content = content[: max(0, max_chars - 1)].rstrip() + "…"
        trimmed.append(ChatTurn(role=turn.role, content=content))
    return trimmed


_GREETING_EN_RE = re.compile(
    r"^(?:hi+|hello+|hey+|good\s+(?:morning|afternoon|evening)|hlo|helo)[!.,\s🙏👋]*$",
    flags=re.IGNORECASE,
)
_GREETING_HINGLISH_RE = re.compile(
    r"^(?:namaste|namaskar|pranam|ram\s*ram|radhe\s*radhe|jai\s*shri\s*krishna|salam|assalam[\s-]*o?[\s-]*alaikum)[!.,\s🙏👋]*$",
    flags=re.IGNORECASE,
)
_GREETING_DEVANAGARI_RE = re.compile(r"^(?:नमस्ते|नमस्कार|प्रणाम|🙏)[!.,\s🙏👋]*$")
_ACK_EN_RE = re.compile(
    r"^(?:thanks|thank\s*you|thx|ty|ok|okay|okie|cool|great|got\s*it|👍|👌)[!.,\s🙏👍👌]*$",
    flags=re.IGNORECASE,
)
_ACK_HINGLISH_RE = re.compile(
    r"^(?:dhanyawad|dhanyavaad|shukriya|theek\s*hai|thik\s*hai|sahi\s*hai|achha|accha)[!.,\s🙏👍]*$",
    flags=re.IGNORECASE,
)
_ACK_DEVANAGARI_RE = re.compile(r"^(?:धन्यवाद|शुक्रिया|ठीक\s*है|ओके)[!.,\s🙏👍]*$")


def _match_fast_path_reply(
    message_text: str, tenant: Tenant, *, booking_enabled: bool
) -> tuple[str, str] | None:
    """Return (kind, reply_text) for pure greetings or acknowledgements; None otherwise."""
    text = (message_text or "").strip()
    if not text or len(text) > 40 or "?" in text or any(ch.isdigit() for ch in text):
        return None
    biz = (tenant.business_name or "us").strip()
    if _GREETING_DEVANAGARI_RE.match(text):
        suffix = " आप किस सेवा, कीमत या बुकिंग के बारे में जानना चाहते हैं?" if booking_enabled else " आप किस सेवा या कीमत के बारे में जानना चाहते हैं?"
        return ("greeting", f"नमस्ते! **{biz}** में आपका स्वागत है।{suffix}")
    if _GREETING_HINGLISH_RE.match(text):
        suffix = " Aap kis service, price ya booking ke baare mein jaanna chahte hain?" if booking_enabled else " Aap kis service ya price ke baare mein jaanna chahte hain?"
        return ("greeting", f"Namaste! **{biz}** mein aapka swagat hai.{suffix}")
    if _GREETING_EN_RE.match(text):
        suffix = " How can I help you today — services, pricing, or booking?" if booking_enabled else " How can I help you today — services, pricing, or details?"
        return ("greeting", f"Hello! Welcome to **{biz}**.{suffix}")
    if _ACK_DEVANAGARI_RE.match(text):
        return ("ack", "धन्यवाद! अगर कोई और सवाल हो तो बेझिझक पूछें।")
    if _ACK_HINGLISH_RE.match(text):
        return ("ack", "Aapka swagat hai! Agar koi aur sawal ho toh zaroor poochein.")
    if _ACK_EN_RE.match(text):
        return ("ack", "You're welcome! Feel free to ask if you need anything else.")
    return None


def _parse_proposed_slots(raw_slots: list[dict[str, object]] | None) -> list[TimeSlot]:
    parsed: list[TimeSlot] = []
    for item in raw_slots or []:
        start = item.get("start_iso")
        end = item.get("end_iso")
        if isinstance(start, str) and isinstance(end, str):
            parsed.append(TimeSlot(start_iso=start, end_iso=end))
    return parsed


def _parse_intake_rules(raw_rules: list[dict[str, object]] | None) -> list[ServiceIntakeRule]:
    parsed: list[ServiceIntakeRule] = []
    for item in raw_rules or []:
        if not isinstance(item, dict):
            continue
        try:
            parsed.append(ServiceIntakeRule.model_validate(item))
        except Exception:
            continue
    return parsed


def _apply_safe_transition(
    lead: Lead,
    target_name: str,
    *,
    escalation_reason: str | None = None,
) -> None:
    target = LeadState(target_name)
    if lead.state == target:
        if target == LeadState.ESCALATED and escalation_reason:
            lead.escalation_reason = escalation_reason
        return
    transition_lead(lead, target, escalation_reason=escalation_reason)


# Enough open slots to cover ~3 full working days so late-day times (e.g. 5 PM) are visible.
BOOKING_SLOT_WINDOW = 60


async def _default_chunk_retriever(
    db: AsyncSession, tenant_id: uuid.UUID, query_text: str
) -> list[RetrievedChunk]:
    return await retrieve_tenant_chunks(db, tenant_id=tenant_id, query_text=query_text, top_k=5)


ProductRetrieverFn = Callable[[AsyncSession, uuid.UUID, str], Awaitable[list]]


async def _default_product_retriever(
    db: AsyncSession, tenant_id: uuid.UUID, query_text: str
) -> list:
    return await retrieve_tenant_products(db, tenant_id=tenant_id, query_text=query_text, top_k=4)


def _format_local_appointment_times(
    start_dt: datetime,
    end_dt: datetime,
    tz_name: str,
) -> tuple[str, str, str]:
    """Convert stored UTC appointment datetimes to tenant-local ISO strings and 12h display text."""
    try:
        tz: ZoneInfo | timezone = ZoneInfo((tz_name or "").strip() or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        try:
            tz = ZoneInfo("Asia/Kolkata")
        except ZoneInfoNotFoundError:
            tz = timezone.utc

    aware_start = start_dt if start_dt.tzinfo is not None else start_dt.replace(tzinfo=timezone.utc)
    aware_end = end_dt if end_dt.tzinfo is not None else end_dt.replace(tzinfo=timezone.utc)
    local_start = aware_start.astimezone(tz)
    local_end = aware_end.astimezone(tz)
    clock = local_start.strftime("%I:%M %p").lstrip("0")
    display_time = f"{local_start.strftime('%a')}, {local_start.day} {local_start.strftime('%b')} at {clock}"
    return local_start.isoformat(), local_end.isoformat(), display_time


async def process_inbound_message(db: AsyncSession, **kwargs):
    """Attribute usage to tenant/lead and honour founder suspension, then run the turn."""
    tenant: Tenant = kwargs["tenant"]
    lead: Lead = kwargs["lead"]
    if getattr(tenant, "is_suspended", False):
        return OrchestratorResult(
            status="skipped_paused",
            reply_text=None,
            lead_state=lead.state,
            critic_verdict="skipped",
        )
    with usage_context(tenant_id=tenant.id, lead_id=lead.id):
        return await _process_inbound_message_impl(db, **kwargs)


async def _process_inbound_message_impl(
    db: AsyncSession,
    *,
    tenant: Tenant,
    lead: Lead,
    message_text: str,
    recent_history: list[ChatTurn] | None = None,
    llm_client: MultiProviderLLMClient | None = None,
    gcal_service: GoogleCalendarService | None = None,
    chunk_retriever: ChunkRetrieverFn | None = None,
    product_retriever: ProductRetrieverFn | None = None,
    escalation_hook: EscalationHookFn | None = None,
) -> OrchestratorResult:
    """Run deterministic turn lifecycle: Billing -> Pause -> Agent 1 -> Agent 2/3 -> Agent 5."""
    # 1. Billing gate
    assert_billing_active(tenant)

    # 2. Escalated pause gate
    if is_ai_paused(lead):
        return OrchestratorResult(
            status="skipped_paused",
            reply_text=None,
            lead_state=lead.state,
            critic_verdict="skipped",
        )

    # 2b. Monthly AI-reply allowance: over the limit -> canned owner-contact reply, zero LLM calls.
    if not await reply_allowance_ok(db, tenant):
        language = lead.preferred_language if lead.preferred_language in OFFTOPIC_HANDOVER_REPLIES else "en"
        reply = QUOTA_HANDOVER_REPLIES[language].format(owner=_owner_label(tenant))  # type: ignore[index]
        msg = _record_outbound_message(
            db,
            tenant=tenant,
            lead=lead,
            content=reply,
            agent_name=QUOTA_AGENT_NAME,
            cited_chunk_ids=[],
            critic_verdict="skipped",
            token_usage={},
        )
        await db.flush()
        return OrchestratorResult(
            status="replied",
            reply_text=reply,
            lead_state=lead.state,
            critic_verdict="skipped",
            source_agent=QUOTA_AGENT_NAME,
            outbound_message=msg,
        )

    now = datetime.now(timezone.utc)
    lead.last_customer_msg_at = now
    history = recent_history or []
    total_usage: dict[str, int] = {}
    booking = booking_on(tenant)

    # 2c. Deterministic fast-path for pure greetings and acknowledgements (0 LLM calls).
    if lead.state in (LeadState.NEW, LeadState.QUALIFYING):
        fast_match = _match_fast_path_reply(message_text, tenant, booking_enabled=booking)
        if fast_match is not None:
            fast_kind, fast_reply = fast_match
            if fast_kind == "greeting" and lead.state == LeadState.NEW:
                _apply_safe_transition(lead, LeadState.QUALIFYING.value)
            msg = _record_outbound_message(
                db,
                tenant=tenant,
                lead=lead,
                content=fast_reply,
                agent_name="fast_path",
                cited_chunk_ids=[],
                critic_verdict="skipped",
                token_usage={},
            )
            await db.flush()
            return OrchestratorResult(
                status="replied",
                reply_text=fast_reply,
                lead_state=lead.state,
                critic_verdict="skipped",
                source_agent="fast_path",
                outbound_message=msg,
                token_usage={},
            )

    # 3. Agent 1: Intake & Language Router. Retrieval on the raw message runs concurrently
    # (the router only calls the LLM, so the DB session is free for the retrieval query).
    retriever = chunk_retriever or _default_chunk_retriever
    with_products = products_on(tenant)
    prod_retriever = product_retriever or _default_product_retriever

    async def _retrieve(query: str):
        # Sequential on one session: chunks first, then products (query embedding is cached).
        chunks = await retriever(db, tenant.id, query)
        prods = await prod_retriever(db, tenant.id, query) if with_products else []
        return chunks, prods

    retrieval_task = asyncio.create_task(_retrieve(message_text))
    try:
        router_res = await run_router_agent(
            RouterInput(
                tenant_id=tenant.id,
                lead_id=lead.id,
                current_state=lead.state.value,  # type: ignore[arg-type]
                business_name=tenant.business_name,
                message_text=message_text,
                recent_history=_trim_history(history, max_turns=3, max_chars=160),
                booking_enabled=booking,
                business_type=getattr(tenant, "business_type", None) or "services",
            ),
            llm_client=llm_client,
        )
    except BaseException:
        retrieval_task.cancel()
        raise
    _merge_usage(total_usage, router_res.token_usage)
    router_out = router_res.data

    lead.preferred_language = router_out.detected_language
    if router_out.extracted_service:
        lead.interested_service = router_out.extracted_service

    # Immediate escalation from Agent 1
    if router_out.requires_escalation or router_out.target_agent == "escalate":
        retrieval_task.cancel()
        reason = router_out.escalation_reason or "Escalated by intake router."
        transition_lead(lead, LeadState.ESCALATED, escalation_reason=reason)
        handover = ESCALATION_HANDOVER_REPLIES[router_out.detected_language]
        msg = _record_outbound_message(
            db,
            tenant=tenant,
            lead=lead,
            content=handover,
            agent_name="1_router",
            cited_chunk_ids=[],
            critic_verdict="skipped",
            token_usage=total_usage,
        )
        await db.flush()
        if escalation_hook is not None:
            await escalation_hook(tenant, lead, reason)
        return OrchestratorResult(
            status="escalated",
            reply_text=handover,
            lead_state=lead.state,
            critic_verdict="skipped",
            source_agent="1_router",
            router_output=router_out,
            outbound_message=msg,
            token_usage=total_usage,
        )

    # Off-topic gate: stop spending LLM calls on people who are only chatting / spamming.
    if _update_offtopic_strikes(tenant, lead, router_out):
        retrieval_task.cancel()
        reply = _offtopic_reply(tenant, router_out.detected_language)
        reason = f"{OFFTOPIC_REASON_PREFIX} {router_out.engagement_quality} x{lead.offtopic_count}"
        transition_lead(lead, LeadState.ESCALATED, escalation_reason=reason)
        msg = _record_outbound_message(
            db,
            tenant=tenant,
            lead=lead,
            content=reply,
            agent_name="1_router",
            cited_chunk_ids=[],
            critic_verdict="skipped",
            token_usage=total_usage,
        )
        await db.flush()
        return OrchestratorResult(
            status="escalated",
            reply_text=reply,
            lead_state=lead.state,
            critic_verdict="skipped",
            source_agent="1_router",
            router_output=router_out,
            outbound_message=msg,
            token_usage=total_usage,
        )

    # 4. Tenant-scoped RAG chunk retrieval
    retrieved_chunks, product_rows = await retrieval_task
    extracted = (router_out.extracted_service or "").strip()
    top_sim = max((c.similarity for c in retrieved_chunks), default=0.0)
    if top_sim < 0.6 and extracted and extracted.lower() != message_text.strip().lower():
        # Service-focused query can surface chunks the raw message missed: merge, best first.
        extra = await retriever(db, tenant.id, extracted)
        merged = {c.chunk_id: c for c in [*retrieved_chunks, *extra]}
        retrieved_chunks = sorted(merged.values(), key=lambda c: c.similarity, reverse=True)[:6]
    if product_rows:
        retrieved_chunks = [
            *retrieved_chunks,
            *(product_to_chunk(p, sim) for p, sim in product_rows),
        ]
    pin = location_point(tenant)
    if router_out.asks_location and pin:
        address = getattr(tenant, "address", None) or f"{pin[0]:.5f}, {pin[1]:.5f}"
        retrieved_chunks = [
            *retrieved_chunks,
            RetrievedChunk(
                chunk_id=uuid.uuid5(tenant.id, "profile-address"),
                source_label="profile:address",
                content=f"Business address: {address}",
                similarity=1.0,
                kind="profile",
            ),
        ]
    grounding_chunks = [
        GroundingChunk(chunk_id=c.chunk_id, content=c.content) for c in retrieved_chunks
    ]

    # 5. Fetch available slots (or live queue summary) and active appointment if routed to Agent 3
    available_slots: list[TimeSlot] = []
    active_appt: Appointment | None = None
    active_appointment_summary: ActiveAppointmentSummary | None = None
    proposed_slots = _parse_proposed_slots(lead.proposed_slots)
    cal_svc = gcal_service or GoogleCalendarService()
    is_token_queue = getattr(tenant, "booking_mode", "time_slots") == "token_queue"
    if router_out.target_agent == "3_booking" and booking:
        appt_stmt = (
            select(Appointment)
            .where(
                Appointment.tenant_id == tenant.id,
                Appointment.lead_id == lead.id,
                Appointment.status.in_(
                    [AppointmentStatus.CONFIRMED, AppointmentStatus.PENDING_APPROVAL]
                ),
            )
            .order_by(Appointment.created_at.desc())
            .limit(1)
        )
        active_appt = (await db.execute(appt_stmt)).scalar_one_or_none()
        if active_appt is not None:
            start_iso, end_iso, display_time = _format_local_appointment_times(
                active_appt.start_time,
                active_appt.end_time,
                tenant.timezone or "Asia/Kolkata",
            )
            active_appointment_summary = ActiveAppointmentSummary(
                id=active_appt.id,
                service_name=active_appt.service_name,
                start_iso=start_iso,
                end_iso=end_iso,
                status=active_appt.status.value,
                display_time=display_time,
            )
        if is_token_queue:
            queue_summary = await summarize_queue_for_ai(db, tenant)
            queue_chunk = RetrievedChunk(
                chunk_id=uuid.uuid5(tenant.id, "live:queue"),
                source_label="live:queue",
                content=queue_summary,
                similarity=1.0,
                kind="profile",
            )
            retrieved_chunks = [*retrieved_chunks, queue_chunk]
            grounding_chunks = [
                *grounding_chunks,
                GroundingChunk(chunk_id=queue_chunk.chunk_id, content=queue_summary),
            ]
        duration = resolve_service_duration(
            tenant, router_out.extracted_service or lead.interested_service
        )
        try:
            available_slots = await cal_svc.find_available_slots(
                tenant, db=db, slot_duration_minutes=duration, max_slots=BOOKING_SLOT_WINDOW
            )
        except CalendarNotConnectedError:
            available_slots = await find_local_available_slots(
                db, tenant, slot_duration_minutes=duration, max_slots=BOOKING_SLOT_WINDOW
            )

    # 6. Execute Agent 2 or Agent 3 + Agent 5 Critic with at most 1 corrective retry
    critic_feedback: str | None = None
    last_critic: CriticOutput | None = None
    rag_out: RagOutput | None = None
    booking_out: BookingOutput | None = None
    retries_used = 0
    source_agent: Literal["2_rag", "3_booking"] = (
        "3_booking" if router_out.target_agent == "3_booking" else "2_rag"
    )

    # Answer cache: self-contained FAQ/price questions, keyed by retrieved-chunk fingerprint
    # so any knowledge edit invalidates automatically (L1 exact -> L1 semantic -> L2 pgvector).
    settings = get_settings()
    cache_key: str | None = None
    cached_rag: RagOutput | None = None
    semantic_l1_key: str | None = None
    semantic_db_id: uuid.UUID | None = None
    query_vec: list[float] | None = None
    cache_variant = f"b{int(booking)}:{getattr(tenant, 'business_type', None) or 'services'}"
    cache_eligible = (
        source_agent == "2_rag"
        and router_out.intent == "faq_pricing"
        and bool(retrieved_chunks)
        and (not history or answer_cache.is_self_contained_query(message_text))
    )
    chunk_fp = answer_cache.chunk_fingerprint(retrieved_chunks) if cache_eligible else ""
    if cache_eligible:
        cache_key = answer_cache.make_key(
            tenant.id,
            router_out.detected_language,
            message_text,
            retrieved_chunks,
            variant=cache_variant,
        )
        cached_rag = answer_cache.get(cache_key)
        if cached_rag is None and settings.semantic_cache_enabled:
            query_vec = get_cached_query_embedding(message_text)
            if query_vec:
                l1_hit = answer_cache.get_semantic_l1(
                    tenant_id=tenant.id,
                    language=router_out.detected_language,
                    variant=cache_variant,
                    fingerprint=chunk_fp,
                    query_embedding=query_vec,
                    extracted_service=router_out.extracted_service,
                    threshold=settings.semantic_cache_threshold,
                )
                if l1_hit is not None:
                    semantic_l1_key, cached_rag = l1_hit
                else:
                    db_hit = await answer_cache.lookup_semantic_db(
                        db,
                        tenant_id=tenant.id,
                        language=router_out.detected_language,
                        variant=cache_variant,
                        fingerprint=chunk_fp,
                        query_embedding=query_vec,
                        extracted_service=router_out.extracted_service,
                        threshold=settings.semantic_cache_threshold,
                    )
                    if db_hit is not None:
                        semantic_db_id, cached_rag = db_hit
                        semantic_l1_key = answer_cache.put_semantic_l1(
                            tenant_id=tenant.id,
                            language=router_out.detected_language,
                            variant=cache_variant,
                            fingerprint=chunk_fp,
                            query_embedding=query_vec,
                            output=cached_rag,
                            extracted_service=router_out.extracted_service,
                        )
    served_from_cache = False

    for attempt in range(2):
        if attempt == 1:
            retries_used = 1

        if source_agent == "2_rag":
            if cached_rag is not None and attempt == 0:
                rag_out = cached_rag
                served_from_cache = True
            else:
                served_from_cache = False
                rag_res = await run_rag_agent(
                    RagInput(
                        tenant_id=tenant.id,
                        lead_id=lead.id,
                        detected_language=router_out.detected_language,
                        query_text=message_text,
                        retrieved_chunks=retrieved_chunks,
                        recent_history=_trim_history(history, max_turns=4, max_chars=250),
                        booking_enabled=booking,
                        business_type=getattr(tenant, "business_type", None) or "services",
                    ),
                    critic_feedback=critic_feedback,
                    llm_client=llm_client,
                )
                _merge_usage(total_usage, rag_res.token_usage)
                rag_out = rag_res.data
            draft_reply = rag_out.draft_reply
            cited_ids = rag_out.cited_chunk_ids
            critic_slots: list[TimeSlot] = []
        else:
            current_for_booking = (
                lead.state.value
                if lead.state in (LeadState.NEW, LeadState.QUALIFYING, LeadState.SLOT_PROPOSED, LeadState.BOOKED)
                else "QUALIFYING"
            )
            booking_res = await run_booking_agent(
                BookingInput(
                    tenant_id=tenant.id,
                    lead_id=lead.id,
                    detected_language=router_out.detected_language,
                    timezone=tenant.timezone or "Asia/Kolkata",
                    current_state=current_for_booking,  # type: ignore[arg-type]
                    customer_name=lead.customer_name,
                    customer_contact_phone=effective_contact_phone(lead),
                    require_contact=True,
                    interested_service=lead.interested_service,
                    active_appointment=active_appointment_summary,
                    proposed_slots=proposed_slots,
                    available_slots=available_slots,
                    service_chunks=grounding_chunks,
                    service_intake_rules=_parse_intake_rules(tenant.service_intake_rules),
                    recent_history=_trim_history(history, max_turns=6, max_chars=300),
                    message_text=message_text,
                ),
                critic_feedback=critic_feedback,
                llm_client=llm_client,
            )
            _merge_usage(total_usage, booking_res.token_usage)
            booking_out = booking_res.data
            draft_reply = booking_out.draft_reply
            cited_ids = booking_out.cited_chunk_ids
            critic_slots = [*proposed_slots, *available_slots]
            if active_appointment_summary is not None:
                critic_slots.append(
                    TimeSlot(
                        start_iso=active_appointment_summary.start_iso,
                        end_iso=active_appointment_summary.end_iso,
                    )
                )

        canned_no_context = (
            source_agent == "2_rag"
            and rag_out is not None
            and (not retrieved_chunks or not rag_out.has_sufficient_context)
        )
        keep_chat_open = canned_no_context and (
            getattr(tenant, "continue_chat_on_no_context", None) is not False
        )
        if keep_chat_open:
            draft_reply = _no_context_continue_reply(tenant, router_out.detected_language)
            cited_ids = []

        # Pre-Flight Critic audit
        critic_in = CriticInput(
            tenant_id=tenant.id,
            customer_message=message_text,
            draft_reply=draft_reply,
            source_agent=source_agent,
            grounding_chunks=grounding_chunks,
            available_slots=critic_slots,
        )
        booking_action = (
            booking_out.action if (source_agent == "3_booking" and booking_out is not None) else None
        )
        has_quoted_prices = (
            bool(rag_out.quoted_prices) if (source_agent == "2_rag" and rag_out is not None) else False
        )
        fast_path_critic = can_skip_llm_critic(
            critic_in,
            booking_action=booking_action,
            has_quoted_prices=has_quoted_prices,
        )
        if served_from_cache or canned_no_context or fast_path_critic:
            # Cached, canned, and provably low-risk drafts skip the extra LLM Critic hop
            # while still running full deterministic price/discount/slot checks.
            last_critic = enforce_critic_hard_rules(
                critic_in,
                CriticOutput(
                    approved=True,
                    reason=(
                        "Served from approved answer cache."
                        if served_from_cache
                        else (
                            "Canned handover reply; deterministic checks only."
                            if canned_no_context
                            else "Low-risk reply; deterministic Critic checks only."
                        )
                    ),
                ),
            )
            if not last_critic.approved and served_from_cache:
                answer_cache.evict(cache_key)
                answer_cache.evict_semantic_l1(semantic_l1_key)
                await answer_cache.evict_semantic_db(db, semantic_db_id)
                cached_rag = None
        else:
            critic_res = await run_critic_agent(critic_in, llm_client=llm_client)
            _merge_usage(total_usage, critic_res.token_usage)
            last_critic = critic_res.data

        if last_critic.approved:
            if (
                source_agent == "2_rag"
                and rag_out is not None
                and cache_eligible
                and not served_from_cache
                and rag_out.has_sufficient_context
                and rag_out.suggested_next_state != "ESCALATED"
            ):
                answer_cache.put(cache_key, rag_out)
                if settings.semantic_cache_enabled:
                    if query_vec is None:
                        query_vec = get_cached_query_embedding(message_text)
                    if query_vec:
                        answer_cache.put_semantic_l1(
                            tenant_id=tenant.id,
                            language=router_out.detected_language,
                            variant=cache_variant,
                            fingerprint=chunk_fp,
                            query_embedding=query_vec,
                            output=rag_out,
                            extracted_service=router_out.extracted_service,
                        )
                        await answer_cache.store_semantic_db(
                            db,
                            tenant_id=tenant.id,
                            language=router_out.detected_language,
                            variant=cache_variant,
                            fingerprint=chunk_fp,
                            normalized_query=answer_cache.normalize_query(message_text),
                            query_embedding=query_vec,
                            output=rag_out,
                            extracted_service=router_out.extracted_service,
                            ttl_days=settings.semantic_cache_ttl_days,
                        )
            appointment: Appointment | None = None
            created_token_card: ChatAttachment | None = None

            if source_agent == "2_rag" and rag_out is not None:
                if keep_chat_open:
                    if lead.state in (LeadState.NEW, LeadState.COLD):
                        _apply_safe_transition(lead, LeadState.QUALIFYING.value)
                else:
                    _apply_safe_transition(
                        lead,
                        rag_out.suggested_next_state,
                        escalation_reason=(
                            "Insufficient knowledge base context for customer query."
                            if rag_out.suggested_next_state == "ESCALATED"
                            else None
                        ),
                    )
            elif source_agent == "3_booking" and booking_out is not None:
                if booking_out.customer_name:
                    lead.customer_name = booking_out.customer_name
                if booking_out.service_name:
                    lead.interested_service = booking_out.service_name

                if booking_out.action == "propose_slots" and booking_out.newly_proposed_slots:
                    lead.proposed_slots = [
                        s.model_dump(mode="json") for s in booking_out.newly_proposed_slots
                    ]
                    if lead.state == LeadState.NEW:
                        transition_lead(lead, LeadState.QUALIFYING)
                    _apply_safe_transition(lead, "SLOT_PROPOSED")
                elif booking_out.action == "confirm_booking" and booking_out.selected_slot is not None:
                    booking_phone = effective_contact_phone(lead) or (
                        None if lead.customer_phone.startswith("web_") else lead.customer_phone
                    )
                    dup_appt = (
                        await find_duplicate_appointment_for_phone(
                            db,
                            tenant.id,
                            phone=booking_phone,
                            start_time=_parse_iso(booking_out.selected_slot.start_iso),
                            end_time=_parse_iso(booking_out.selected_slot.end_iso),
                        )
                        if booking_phone
                        else None
                    )
                    if dup_appt is not None:
                        draft_reply = (
                            "This phone number already has an active booking for that appointment time. "
                            "If you'd like to change it, please cancel your existing appointment first."
                        )
                        lead.proposed_slots = []
                    else:
                        svc_name = booking_out.service_name or lead.interested_service or "Appointment"
                        intake_notes_clean = (booking_out.intake_notes or "").strip()
                        booking_notes = (
                            f"Pre-visit intake: {intake_notes_clean}" if intake_notes_clean else None
                        )
                        try:
                            appointment = await cal_svc.book_appointment(
                                db,
                                tenant=tenant,
                                lead=lead,
                                slot=booking_out.selected_slot,
                                service_name=svc_name,
                                quoted_price=booking_out.quoted_price,
                                notes=booking_notes,
                            )
                        except CalendarNotConnectedError:
                            appointment = await book_local_appointment(
                                db,
                                tenant=tenant,
                                lead=lead,
                                slot=booking_out.selected_slot,
                                service_name=svc_name,
                                quoted_price=booking_out.quoted_price,
                                notes=booking_notes,
                            )
                        if is_token_queue or getattr(tenant, "require_booking_approval", False):
                            active_sess = resolve_active_session(tenant)
                            contact_phone = effective_contact_phone(lead) or lead.customer_phone
                            booked_mins = (
                                slot_duration_minutes(
                                    booking_out.selected_slot.start_iso,
                                    booking_out.selected_slot.end_iso,
                                )
                                or resolve_service_duration(tenant, svc_name)
                            )
                            parsed_dt = format_iso_date_time(
                                booking_out.selected_slot.start_iso,
                                getattr(tenant, "timezone", None) or "Asia/Kolkata",
                            )
                            if parsed_dt is not None:
                                date_str, time_str = parsed_dt
                                token_notes = (
                                    f"Service: {svc_name}\nDate : {date_str}\n"
                                    f"Time : {time_str}\nDuration : {booked_mins} min"
                                )
                            else:
                                token_notes = (
                                    f"{svc_name} · {booking_out.selected_slot.start_iso} ({booked_mins} min)"
                                )
                            if intake_notes_clean:
                                token_notes = f"{token_notes}\n{intake_notes_clean}"
                            token_source = (
                                "web" if lead.customer_phone.startswith("web_") else "whatsapp"
                            )
                            created_token = await request_token(
                                db,
                                tenant,
                                customer_name=lead.customer_name or "Customer",
                                customer_phone=contact_phone,
                                session_key=active_sess["key"],
                                source=token_source,
                                lead_id=lead.id,
                                notes=token_notes,
                                duration_minutes=booked_mins,
                            )
                            tracker_url = (
                                _tracker_link(
                                    tenant,
                                    settings.web_base_url,
                                    session_key=active_sess["key"],
                                    phone=contact_phone,
                                    source=token_source,
                                )
                                or None
                            )
                            created_token_card = ChatAttachment.model_validate(
                                _build_token_card(
                                    tenant,
                                    created_token,
                                    session_label=active_sess["label"],
                                    link=tracker_url,
                                )
                            )
                            draft_reply = _build_pending_approval_reply(
                                router_out.detected_language,
                                service_name=svc_name,
                                business_name=tenant.business_name,
                                date_str=date_str if parsed_dt else None,
                                time_str=time_str if parsed_dt else None,
                            )
                        lead.proposed_slots = []
                        _apply_safe_transition(lead, "BOOKED")
                elif booking_out.action == "cancel_booking" and active_appt is not None:
                    active_appt.status = AppointmentStatus.CANCELLED
                    tok_stmt = select(QueueToken).where(
                        QueueToken.tenant_id == tenant.id,
                        QueueToken.lead_id == lead.id,
                        QueueToken.status.in_(
                            [
                                QueueTokenStatus.PENDING_APPROVAL.value,
                                QueueTokenStatus.WAITING.value,
                                QueueTokenStatus.CALLED.value,
                            ]
                        ),
                    )
                    active_tokens = list((await db.execute(tok_stmt)).scalars().all())
                    for tok in active_tokens:
                        tok.status = QueueTokenStatus.CANCELLED.value
                    lead.proposed_slots = []
                    _apply_safe_transition(lead, "QUALIFYING")
                else:
                    _apply_safe_transition(
                        lead,
                        booking_out.next_state,
                        escalation_reason=(
                            "No available calendar slots to propose."
                            if booking_out.next_state == "ESCALATED"
                            else None
                        ),
                    )

            real_chunk_ids = {c.chunk_id for c in retrieved_chunks if c.kind == "chunk"}
            cited_ids = [cid for cid in cited_ids if cid in real_chunk_ids]
            cards: list = []
            if source_agent == "2_rag":
                cited_urls = [
                    (c.url, c.source_label)
                    for c in retrieved_chunks
                    if c.kind == "chunk" and c.url and c.chunk_id in set(cited_ids)
                ]
                cards = build_attachments(
                    tenant=tenant,
                    products=product_rows,
                    cited_urls=cited_urls,
                    asks_product=router_out.asks_product,
                    asks_location=router_out.asks_location,
                )
            if created_token_card is not None:
                cards.append(created_token_card)
            msg = _record_outbound_message(
                db,
                tenant=tenant,
                lead=lead,
                content=draft_reply,
                agent_name=source_agent,
                cited_chunk_ids=cited_ids,
                critic_verdict="approved",
                token_usage=total_usage,
                attachments=cards,
            )
            lead.last_outbound_msg_at = now
            await db.flush()

            if lead.state == LeadState.ESCALATED and escalation_hook is not None:
                await escalation_hook(
                    tenant, lead, lead.escalation_reason or "Escalated after agent decision."
                )

            return OrchestratorResult(
                status="escalated" if lead.state == LeadState.ESCALATED else "replied",
                reply_text=draft_reply,
                lead_state=lead.state,
                critic_verdict="approved",
                source_agent=source_agent,
                router_output=router_out,
                critic_output=last_critic,
                outbound_message=msg,
                attachments=cards,
                appointment=appointment,
                needs_contact=bool(
                    source_agent == "3_booking" and booking_out is not None and booking_out.needs_contact
                ),
                retries_used=retries_used,
                token_usage=total_usage,
            )

        # Critic rejected: immediate escalate if should_escalate=True
        if last_critic.should_escalate:
            break
        critic_feedback = last_critic.correction_instruction or last_critic.reason

    # Failed Critic (either should_escalate=True or exhausted max 1 retry)
    reason = (
        f"Critic rejected ({last_critic.violation_type}): {last_critic.reason}"
        if last_critic is not None
        else "Critic rejected draft."
    )
    transition_lead(lead, LeadState.ESCALATED, escalation_reason=reason)
    handover = ESCALATION_HANDOVER_REPLIES[router_out.detected_language]
    msg = _record_outbound_message(
        db,
        tenant=tenant,
        lead=lead,
        content=handover,
        agent_name="5_critic",
        cited_chunk_ids=[],
        critic_verdict="rejected",
        token_usage=total_usage,
    )
    lead.last_outbound_msg_at = now
    await db.flush()
    if escalation_hook is not None:
        await escalation_hook(tenant, lead, reason)

    return OrchestratorResult(
        status="escalated",
        reply_text=handover,
        lead_state=lead.state,
        critic_verdict="rejected",
        source_agent=source_agent,
        router_output=router_out,
        critic_output=last_critic,
        outbound_message=msg,
        retries_used=retries_used,
        token_usage=total_usage,
    )


def _record_outbound_message(
    db: AsyncSession,
    *,
    tenant: Tenant,
    lead: Lead,
    content: str,
    agent_name: str,
    cited_chunk_ids: list[uuid.UUID],
    critic_verdict: Literal["approved", "rejected", "skipped"],
    token_usage: dict[str, int],
    attachments: list | None = None,
) -> Message:
    direction = (
        MessageDirection.DRAFT
        if tenant.automation_mode == AutomationMode.DRAFT
        else MessageDirection.OUTBOUND
    )
    msg = Message(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        lead_id=lead.id,
        direction=direction,
        content=content,
        agent_name=agent_name,
        cited_chunk_ids=cited_chunk_ids,
        critic_verdict=critic_verdict,
        token_usage=token_usage,
        attachments=[a.model_dump(mode="json") for a in attachments or []],
    )
    db.add(msg)
    return msg
