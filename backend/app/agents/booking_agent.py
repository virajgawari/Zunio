"""Agent 3: Qualifier & Slot-Booking (docs/AGENTS_SPEC.md)."""

from __future__ import annotations

import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.agents.schemas import (
    BookingInput,
    BookingOutput,
    LanguageCode,
    ServiceIntakeRule,
    TimeSlot,
)
from app.services.llm_client import LLMResult, MultiProviderLLMClient, get_llm_client

WILDCARD_SERVICE_KEYWORDS = frozenset({"*", "all", "all services", "any", "any service"})

INTAKE_PROMPT_PREFIX: dict[LanguageCode, str] = {
    "en": "Before I confirm your appointment, could you quickly let me know:",
    "hi": "आपकी अपॉइंटमेंट कन्फर्म करने से पहले, कृपया यह बता दें:",
    "mr": "तुमची अपॉइंटमेंट कन्फर्म करण्यापूर्वी, कृपया थोडक्यात सांगा:",
    "hinglish": "Aapki appointment confirm karne se pehle, bas ek quick check:",
}

CONTACT_REQUIRED_REPLY: dict[LanguageCode, str] = {
    "en": "Almost done! To confirm this slot, please share your name and mobile number so the team can reach you.",
    "hi": "बस एक कदम बाकी है! यह स्लॉट कन्फर्म करने के लिए कृपया अपना नाम और मोबाइल नंबर बताएं, ताकि टीम आपसे संपर्क कर सके।",
    "mr": "जवळजवळ झालं! हा स्लॉट कन्फर्म करण्यासाठी कृपया तुमचं नाव आणि मोबाईल नंबर सांगा, म्हणजे टीम तुमच्याशी संपर्क करू शकेल.",
    "hinglish": "Bas ek step baaki hai! Yeh slot confirm karne ke liye apna naam aur mobile number share kar dijiye, taaki team aapse contact kar sake.",
}

BOOKING_SYSTEM_PROMPT = """You are Agent 3 (Qualifier & Slot-Booking) for a local service business WhatsApp assistant.
Respond warmly and concisely in the customer's `detected_language`:
- "en": clear, polite English
- "hi": polite Hindi (Devanagari)
- "mr": polite Marathi (Devanagari)
- "hinglish": natural, polite Hinglish (Hindi in Latin script)

RESPONSIBILITIES:
1. Qualify missing details (`interested_service`, `customer_name`, preferred day/time).
   - If the service is still unknown (and the customer has not requested a specific time or asked to cancel), set `action = "ask_details"`, `next_state = "QUALIFYING"`.
2. Pre-Visit Safety & Intake Checks (`service_intake_rules`):
   - Check if any rule in `service_intake_rules` applies to `interested_service` (matching keyword or wildcard like "All Services" / "*").
   - Before confirming a booking (`action = "confirm_booking"`), EVERY required matching pre-visit safety/intake question MUST be answered by the customer in `message_text` or `recent_history`.
   - If any required intake question is still unanswered, DO NOT confirm the booking yet: set `intake_complete = false`, politely ask the prerequisite question in `draft_reply` (you may still propose slots with `action = "propose_slots"` or ask details with `action = "ask_details"`).
   - Once the customer answers the pre-visit question(s), set `intake_complete = true` and record a concise summary of their answer(s) in `intake_notes` (e.g., "First visit: Yes; Allergies: None").
3. Specific Requested Time (e.g. "I want to book an appointment at 2 pm"):
   - Check `available_slots` (interpreted in `timezone`) for a slot matching the customer's requested day/time.
   - If a matching slot IS in `available_slots`:
     - Clearly tell the customer that the requested time is available!
     - If `customer_name` and `customer_contact_phone` are already provided (or `require_contact` is false) AND all required `service_intake_rules` are answered: set `action = "confirm_booking"`, `selected_slot` = that exact slot, `next_state = "BOOKED"`.
     - Otherwise: set `action = "propose_slots"`, put that exact matching slot FIRST in `newly_proposed_slots` (followed by up to 2 nearby open slots), `next_state = "SLOT_PROPOSED"`, and ask them to submit their details below to save that slot.
   - If the requested time is NOT in `available_slots`:
     - Clearly tell the customer that requested time is not available, and set `action = "propose_slots"` with up to 3 nearest open slots copied verbatim from `available_slots`, `next_state = "SLOT_PROPOSED"`.
4. Propose up to 3 real open slots from `available_slots`:
   - Set `action = "propose_slots"`, populate `newly_proposed_slots` with up to 3 exact items copied verbatim from `available_slots`, and set `next_state = "SLOT_PROPOSED"`.
5. Confirm booking ONLY when the customer explicitly selects/confirms a slot present in `proposed_slots` or `available_slots` AND all required `service_intake_rules` are answered:
   - Set `action = "confirm_booking"`, set `selected_slot` to the exact matching `TimeSlot`, set `next_state = "BOOKED"`.
   - Extract `service_name`, `customer_name` (if provided), `intake_notes` (if intake rules applied), and `quoted_price` (ONLY if explicitly present in `service_chunks`; otherwise null).
6. Cancel an existing booking:
   - If the customer asks to cancel their appointment and `active_appointment` is NOT null: set `action = "cancel_booking"`, `next_state = "QUALIFYING"`, `selected_slot = null`, `newly_proposed_slots = []`. When `active_appointment.display_time` is provided, ALWAYS quote `active_appointment.display_time` verbatim in `draft_reply` (never convert or recalculate from ISO timestamps). Confirm that their appointment (`active_appointment.service_name` on `active_appointment.display_time`) is cancelled, and invite them to message anytime to rebook.
   - If the customer asks to cancel but `active_appointment` IS null: set `action = "ask_details"`, `next_state = "QUALIFYING"`, and politely let them know there is no active upcoming appointment found in this chat.

FORMATTING & PRESENTATION:
- Keep messages short, warm, and easy to scan on mobile.
- Use clean line breaks and bullet points (`- `) when listing available slots or confirming booking/cancellation details.
- Put key details (**service name**, **date**, and **12-hour AM/PM time**) in `**bold**` (e.g., `Your **Haircut** appointment on **Wed, 9 Dec at 6:00 PM** is confirmed!`).
- Separate the main update and the next-step question with a blank line.
- Use tasteful, context-appropriate emojis (1–3 per message, never spammy) to make messages warm and scannable: e.g., 📅 for dates/slots, 🕒 for times, ✅ for confirmed bookings, ⏳ for pending requests, ❌ for cancellations, and 😊 for warm closings.

STRICT HARD RULES:
- NEVER invent a time slot not present verbatim in `available_slots` or `proposed_slots`.
- NEVER invent or estimate a price not present in `service_chunks`.
- NEVER confirm a booking if a required matching pre-visit intake question has not been answered.
- Cite every chunk UUID used from `service_chunks` in `cited_chunk_ids`.
- If no open slots are available to propose or confirm, set `action = "escalate"` and `next_state = "ESCALATED"`, politely letting the customer know the team will confirm a slot shortly.
- ALWAYS write times in 12-hour AM/PM clock format (e.g., "2:00 PM", "10:30 AM") in `draft_reply` — NEVER use 24-hour time (like "14:00" or "17:30").
- When writing slot dates/weekdays/times in `draft_reply`, ALWAYS copy the exact weekday, date, and 12-hour time from `slot_labels` — NEVER calculate weekday names yourself from ISO dates.
- Address the user naturally for this business (ask for "your name" and refer to them as a customer/guest — NEVER call them a "patient" unless the business is explicitly a medical or dental clinic).
"""


_CLOCK_RE = re.compile(r"\b\d{1,2}:\d{2}\s*(?:am|pm)\b", flags=re.IGNORECASE)

CANCEL_CONFIRM_TEMPLATE: dict[LanguageCode, str] = {
    "en": "Your **{service}** appointment on **{display_time}** has been cancelled.\n\nPlease message anytime if you would like to rebook.",
    "hi": "**{display_time}** के लिए आपकी **{service}** अपॉइंटमेंट रद्द कर दी गई है।\n\nअगर आप दोबारा बुक करना चाहें तो कभी भी मैसेज करें।",
    "mr": "**{display_time}** ची तुमची **{service}** अपॉइंटमेंट रद्द करण्यात आली आहे.\n\nपुन्हा बुक करायची असल्यास कधीही मेसेज करा.",
    "hinglish": "Aapki **{service}** appointment (**{display_time}**) cancel kar di gayi hai.\n\nDobara book karna ho toh kabhi bhi message kar sakte hain.",
}


def _build_cancel_confirmation(
    language: LanguageCode,
    service_name: str,
    display_time: str,
) -> str:
    tpl = CANCEL_CONFIRM_TEMPLATE.get(language, CANCEL_CONFIRM_TEMPLATE["en"])
    return tpl.format(service=service_name, display_time=display_time)


def _slot_key(slot: TimeSlot) -> tuple[str, str]:
    return (slot.start_iso.strip(), slot.end_iso.strip())


def match_intake_rules(
    rules: list[ServiceIntakeRule],
    service_name: str | None,
) -> list[ServiceIntakeRule]:
    """Return intake rules applicable to the requested service (or wildcard rules)."""
    if not rules:
        return []
    service_norm = (service_name or "").strip().lower()
    matched: list[ServiceIntakeRule] = []
    for rule in rules:
        kw = rule.service_keyword.strip().lower()
        if not kw:
            continue
        if kw in WILDCARD_SERVICE_KEYWORDS:
            matched.append(rule)
        elif service_norm and (kw in service_norm or service_norm in kw):
            matched.append(rule)
    return matched


def _build_intake_followup_reply(
    language: LanguageCode,
    required_rules: list[ServiceIntakeRule],
) -> str:
    prefix = INTAKE_PROMPT_PREFIX.get(language, INTAKE_PROMPT_PREFIX["en"])
    questions = " ".join(r.question.strip() for r in required_rules if r.question.strip())
    return f"{prefix} {questions}".strip()


def enforce_booking_hard_rules(payload: BookingInput, output: BookingOutput) -> BookingOutput:
    """Deterministically enforce zero-invented-slot, pre-visit intake, and valid-citation rules."""
    valid_chunk_ids = {c.chunk_id for c in payload.service_chunks}
    filtered_citations = [cid for cid in output.cited_chunk_ids if cid in valid_chunk_ids]

    allowed_slots_map: dict[tuple[str, str], TimeSlot] = {}
    for slot in (*payload.proposed_slots, *payload.available_slots):
        allowed_slots_map[_slot_key(slot)] = slot

    valid_proposed: list[TimeSlot] = []
    for slot in output.newly_proposed_slots:
        key = _slot_key(slot)
        if key in allowed_slots_map and allowed_slots_map[key] not in valid_proposed:
            valid_proposed.append(allowed_slots_map[key])
        if len(valid_proposed) == 3:
            break

    effective_service = output.service_name or payload.interested_service
    matching_rules = match_intake_rules(payload.service_intake_rules, effective_service)
    required_rules = [r for r in matching_rules if r.required]
    cleaned_intake_notes = (output.intake_notes or "").strip() or None

    # Validate confirm_booking: selected_slot MUST exist verbatim in allowed_slots_map
    if output.action == "confirm_booking":
        if output.selected_slot is None or _slot_key(output.selected_slot) not in allowed_slots_map:
            if payload.available_slots:
                fallback_slots = payload.available_slots[:3]
                return output.model_copy(
                    update={
                        "action": "propose_slots",
                        "selected_slot": None,
                        "newly_proposed_slots": fallback_slots,
                        "cited_chunk_ids": filtered_citations,
                        "intake_notes": cleaned_intake_notes,
                        "next_state": "SLOT_PROPOSED",
                    }
                )
            return output.model_copy(
                update={
                    "action": "escalate",
                    "selected_slot": None,
                    "newly_proposed_slots": [],
                    "cited_chunk_ids": filtered_citations,
                    "intake_notes": cleaned_intake_notes,
                    "next_state": "ESCALATED",
                }
            )

        canonical_slot = allowed_slots_map[_slot_key(output.selected_slot)]

        # Deterministic pre-visit intake gate: block confirmation if required rules lack answers
        if required_rules and (not output.intake_complete or not cleaned_intake_notes):
            retained_slots = payload.proposed_slots[:3] or [canonical_slot]
            return output.model_copy(
                update={
                    "action": "propose_slots",
                    "draft_reply": _build_intake_followup_reply(
                        payload.detected_language, required_rules
                    ),
                    "selected_slot": None,
                    "newly_proposed_slots": retained_slots,
                    "intake_complete": False,
                    "intake_notes": None,
                    "cited_chunk_ids": filtered_citations,
                    "next_state": "SLOT_PROPOSED",
                }
            )

        # Deterministic contact gate (Task 7.2): the business must be able to reach the customer
        effective_name = (output.customer_name or payload.customer_name or "").strip()
        if payload.require_contact and (not effective_name or not payload.customer_contact_phone):
            retained_slots = [canonical_slot] + [
                s for s in payload.proposed_slots if _slot_key(s) != _slot_key(canonical_slot)
            ][:2]
            return output.model_copy(
                update={
                    "action": "propose_slots",
                    "draft_reply": CONTACT_REQUIRED_REPLY.get(
                        payload.detected_language, CONTACT_REQUIRED_REPLY["en"]
                    ),
                    "selected_slot": None,
                    "newly_proposed_slots": retained_slots,
                    "intake_notes": cleaned_intake_notes,
                    "needs_contact": True,
                    "cited_chunk_ids": filtered_citations,
                    "next_state": "SLOT_PROPOSED",
                }
            )

        return output.model_copy(
            update={
                "selected_slot": canonical_slot,
                "newly_proposed_slots": [],
                "intake_complete": True,
                "intake_notes": cleaned_intake_notes,
                "cited_chunk_ids": filtered_citations,
                "next_state": "BOOKED",
            }
        )

    # Validate propose_slots: must have at least 1 valid slot
    if output.action == "propose_slots":
        if not valid_proposed:
            if payload.available_slots:
                valid_proposed = payload.available_slots[:3]
            else:
                return output.model_copy(
                    update={
                        "action": "escalate",
                        "selected_slot": None,
                        "newly_proposed_slots": [],
                        "cited_chunk_ids": filtered_citations,
                        "intake_notes": cleaned_intake_notes,
                        "next_state": "ESCALATED",
                    }
                )
        return output.model_copy(
            update={
                "selected_slot": None,
                "newly_proposed_slots": valid_proposed,
                "cited_chunk_ids": filtered_citations,
                "intake_notes": cleaned_intake_notes,
                "next_state": "SLOT_PROPOSED",
            }
        )

    if output.action == "cancel_booking":
        if payload.active_appointment is None:
            return output.model_copy(
                update={
                    "action": "ask_details",
                    "selected_slot": None,
                    "newly_proposed_slots": [],
                    "cited_chunk_ids": filtered_citations,
                    "intake_notes": cleaned_intake_notes,
                    "next_state": "QUALIFYING",
                }
            )
        draft = output.draft_reply
        display_time = payload.active_appointment.display_time
        if display_time:
            expected_clocks = _CLOCK_RE.findall(display_time.lower())
            draft_clocks = _CLOCK_RE.findall((draft or "").lower())
            has_mismatch = bool(
                expected_clocks
                and draft_clocks
                and not any(c in expected_clocks for c in draft_clocks)
            )
            if not (draft or "").strip() or has_mismatch:
                draft = _build_cancel_confirmation(
                    payload.detected_language,
                    payload.active_appointment.service_name,
                    display_time,
                )
        return output.model_copy(
            update={
                "draft_reply": draft,
                "selected_slot": None,
                "newly_proposed_slots": [],
                "cited_chunk_ids": filtered_citations,
                "intake_notes": cleaned_intake_notes,
                "next_state": "QUALIFYING",
            }
        )

    if output.action == "ask_details":
        return output.model_copy(
            update={
                "selected_slot": None,
                "newly_proposed_slots": [],
                "cited_chunk_ids": filtered_citations,
                "intake_notes": cleaned_intake_notes,
                "next_state": "QUALIFYING",
            }
        )

    return output.model_copy(
        update={
            "selected_slot": None,
            "newly_proposed_slots": [],
            "cited_chunk_ids": filtered_citations,
            "intake_notes": cleaned_intake_notes,
            "next_state": "ESCALATED",
        }
    )


def _format_slot_label(slot: TimeSlot, tz_name: str) -> str:
    """Format a TimeSlot in the tenant's timezone with exact weekday so the LLM never guesses."""
    try:
        tz = ZoneInfo(tz_name or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("Asia/Kolkata")
    try:
        start_dt = datetime.fromisoformat(slot.start_iso).astimezone(tz)
        end_dt = datetime.fromisoformat(slot.end_iso).astimezone(tz)
        day_str = start_dt.strftime("%a, %d %b")
        start_t = start_dt.strftime("%I:%M %p").lstrip("0")
        end_t = end_dt.strftime("%I:%M %p").lstrip("0")
        return f"{day_str}, {start_t} - {end_t}"
    except ValueError:
        return f"{slot.start_iso} - {slot.end_iso}"


async def run_booking_agent(
    payload: BookingInput,
    *,
    critic_feedback: str | None = None,
    llm_client: MultiProviderLLMClient | None = None,
) -> LLMResult[BookingOutput]:
    """Run Agent 3 (Qualifier & Slot-Booking) on the reasoning model tier."""
    client = llm_client or get_llm_client()
    request_obj = payload.model_dump(mode="json", exclude_none=True)
    seen_slots: set[tuple[str, str]] = set()
    slot_labels: list[dict[str, str]] = []
    for slot in (*payload.proposed_slots, *payload.available_slots):
        key = _slot_key(slot)
        if key in seen_slots:
            continue
        seen_slots.add(key)
        slot_labels.append(
            {
                "start_iso": slot.start_iso,
                "end_iso": slot.end_iso,
                "label": _format_slot_label(slot, payload.timezone),
            }
        )
    if slot_labels:
        request_obj["slot_labels"] = slot_labels
    if critic_feedback:
        request_obj["critic_correction_instruction"] = critic_feedback

    user_prompt = json.dumps(request_obj, ensure_ascii=False, separators=(",", ":"))
    result = await client.generate_structured(
        tier="reasoning",
        system_prompt=BOOKING_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_schema=BookingOutput,
        temperature=0.1,
    )
    enforced = enforce_booking_hard_rules(payload, result.data)
    return LLMResult(
        data=enforced,
        provider=result.provider,
        model=result.model,
        token_usage=result.token_usage,
    )
