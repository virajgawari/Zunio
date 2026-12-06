"""Agent 4: Autonomous Chaser (docs/AGENTS_SPEC.md)."""

from __future__ import annotations

import json
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.agents.schemas import ChaserInput, ChaserOutput
from app.core.models import Lead, LeadState, Tenant
from app.core.state_machine import is_billing_active, transition_lead
from app.services.llm_client import LLMResult, MultiProviderLLMClient, get_llm_client

CHASABLE_STATES = frozenset({LeadState.QUALIFYING, LeadState.SLOT_PROPOSED})

# Cadence thresholds by current chaser_step -> (min_elapsed, next_step)
CHASER_CADENCE: dict[int, tuple[timedelta, int]] = {
    0: (timedelta(hours=2), 1),
    1: (timedelta(hours=24), 2),
    2: (timedelta(hours=72), 3),
}

QUIET_START = time(21, 30)  # 9:30 PM local time
QUIET_END = time(8, 30)  # 8:30 AM local time

CHASER_SYSTEM_PROMPT = """You are Agent 4 (Autonomous Chaser) for a local business WhatsApp assistant.
Write a short, warm, non-pushy follow-up message in the customer's `detected_language`:
- "en": polite English
- "hi": polite Hindi (Devanagari)
- "mr": polite Marathi (Devanagari)
- "hinglish": natural, polite Hinglish (Hindi in Latin script)

CADENCE RULES:
- If `booking_enabled` is false, never mention booking or appointments; nudge toward asking a question or looking at products instead.
- `chaser_step == 1` (2h nudge): Gentle reminder checking if they still want to book (or, when booking is off, have any question). Keep `next_state` as current active state (`QUALIFYING` or `SLOT_PROPOSED`).
- `chaser_step == 2` (24h nudge): Friendly check-in noting slots are still open if they'd like to schedule.
- `chaser_step == 3` (72h final close): Polite closing message saying no worries and they can message anytime later. MUST set `next_state = "COLD"`.

STRICT RULES:
- NEVER invent prices, discounts, or new time slots.
- Keep messages under 2 sentences.
"""


def is_in_quiet_hours(timezone_name: str, now_utc: datetime) -> bool:
    """Return True if tenant local time is between 21:30 (9:30 PM) and 08:30 (8:30 AM)."""
    tz = ZoneInfo(timezone_name or "Asia/Kolkata")
    local_t = now_utc.astimezone(tz).time()
    return local_t >= QUIET_START or local_t < QUIET_END


def evaluate_chaser_eligibility(
    tenant: Tenant,
    lead: Lead,
    *,
    now_utc: datetime,
) -> int | None:
    """Return the next chaser_step (1, 2, or 3) if eligible right now, else None."""
    if not is_billing_active(tenant.plan_status):
        return None
    if lead.state not in CHASABLE_STATES:
        return None
    if lead.chaser_step not in CHASER_CADENCE:
        return None
    if is_in_quiet_hours(tenant.timezone or "Asia/Kolkata", now_utc):
        return None

    reference_time = lead.last_chaser_at or lead.last_outbound_msg_at
    if reference_time is None:
        return None

    min_elapsed, next_step = CHASER_CADENCE[lead.chaser_step]
    if now_utc - reference_time < min_elapsed:
        return None
    return next_step


def apply_chaser_step(lead: Lead, *, next_step: int, now_utc: datetime) -> Lead:
    """Advance lead.chaser_step and transition to COLD on step 3."""
    lead.chaser_step = next_step
    lead.last_chaser_at = now_utc
    lead.last_outbound_msg_at = now_utc
    if next_step >= 3:
        transition_lead(lead, LeadState.COLD)
    return lead


def enforce_chaser_hard_rules(
    payload: ChaserInput, output: ChaserOutput, *, current_state: LeadState
) -> ChaserOutput:
    """Deterministically enforce step 3 -> COLD and preserve active state on steps 1–2."""
    if payload.chaser_step >= 3:
        return output.model_copy(update={"next_state": "COLD"})
    expected = "SLOT_PROPOSED" if current_state == LeadState.SLOT_PROPOSED else "QUALIFYING"
    if output.next_state != expected:
        return output.model_copy(update={"next_state": expected})
    return output


async def run_chaser_agent(
    payload: ChaserInput,
    *,
    current_state: LeadState = LeadState.QUALIFYING,
    llm_client: MultiProviderLLMClient | None = None,
) -> LLMResult[ChaserOutput]:
    """Run Agent 4 (Autonomous Chaser) on the fast model tier."""
    client = llm_client or get_llm_client()
    user_prompt = json.dumps(payload.model_dump(mode="json"), ensure_ascii=False)
    result = await client.generate_structured(
        tier="fast",
        system_prompt=CHASER_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_schema=ChaserOutput,
        temperature=0.3,
    )
    enforced = enforce_chaser_hard_rules(payload, result.data, current_state=current_state)
    return LLMResult(
        data=enforced,
        provider=result.provider,
        model=result.model,
        token_usage=result.token_usage,
    )
