"""Agent 6: 9 PM Daily Digest & Owner Command Parser (docs/AGENTS_SPEC.md)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.schemas import OwnerCommandOutput
from app.core.models import Lead, LeadState, Tenant
from app.core.state_machine import transition_lead
from app.services.gcal import CalendarNotConnectedError, GoogleCalendarService
from app.services.ingestion import ingest_text
from app.services.llm_client import LLMResult, MultiProviderLLMClient, get_llm_client

OWNER_COMMAND_SYSTEM_PROMPT = """You are Agent 6 (Owner Command Parser) for a local service business WhatsApp assistant.
The business owner has sent an operational command from their own WhatsApp number.
Parse it strictly into `OwnerCommandOutput`:
- `block_calendar`: Owner wants to close/block hours on Google Calendar (e.g., "Clinic closed tomorrow 2-5 PM").
  Return `start_iso` and `end_iso` in ISO-8601 format with the tenant's timezone offset, and a brief `note_content` explaining the closure.
- `update_note`: Owner wants to add a temporary FAQ/pricing/holiday notice (e.g., "Dr. Sharma is on leave Friday").
  Return `note_content`.
- `resume_lead`: Owner wants to resume AI for an escalated customer (e.g., "Resume +919820012345").
  Return `target_customer_phone`.
- `unknown`: Anything else.

Always include a crisp 1-sentence `owner_confirmation_reply`.
"""


@dataclass(slots=True)
class DailyDigestMetrics:
    business_name: str
    date_label: str
    leads_handled: int
    appointments_booked: int
    escalations: int
    estimated_revenue_saved: float
    currency: str = "INR"


@dataclass(slots=True)
class WeeklyRoiMetrics:
    business_name: str
    period_label: str
    leads_handled: int
    bookings_won: int
    bookings_value: float
    after_hours_bookings: int
    after_hours_value: float
    price_guardrails: int
    reminders_sent: int
    currency: str = "INR"


@dataclass(slots=True)
class OwnerCommandExecutionResult:
    command_type: str
    executed: bool
    confirmation_reply: str
    gcal_event_id: str | None = None
    chunks_created: int = 0
    resumed_lead_id: str | None = None


def format_daily_digest(metrics: DailyDigestMetrics) -> str:
    """Format a deterministic 5-line 9 PM WhatsApp daily digest from SQL aggregates."""
    symbol = "₹" if metrics.currency.upper() == "INR" else f"{metrics.currency.upper()} "
    revenue_str = f"{symbol}{metrics.estimated_revenue_saved:,.0f}"
    lines = [
        f"📊 Daily Digest — {metrics.business_name} ({metrics.date_label})",
        f"💬 Leads handled today: {metrics.leads_handled}",
        f"📅 Appointments booked: {metrics.appointments_booked}",
        f"🚨 Escalations needing you: {metrics.escalations}",
        f"💰 Est. revenue captured: {revenue_str}",
    ]
    return "\n".join(lines)


def format_weekly_roi_report(metrics: WeeklyRoiMetrics) -> str:
    """Deterministic weekly ROI summary built from SQL aggregates (no LLM, no invented numbers)."""
    symbol = "₹" if metrics.currency.upper() == "INR" else f"{metrics.currency.upper()} "
    lines = [
        f"📈 Weekly ROI Report — {metrics.business_name} ({metrics.period_label})",
        f"💬 Leads handled: {metrics.leads_handled}",
        f"📅 Bookings won by the AI: {metrics.bookings_won} ({symbol}{metrics.bookings_value:,.0f})",
        f"🌙 After-hours bookings: {metrics.after_hours_bookings} ({symbol}{metrics.after_hours_value:,.0f})",
        f"🛡️ Price/discount guardrails triggered: {metrics.price_guardrails}",
        f"⏰ Reminders sent: {metrics.reminders_sent}",
    ]
    return "\n".join(lines)


async def parse_owner_command(
    *,
    tenant: Tenant,
    command_text: str,
    now_iso: str | None = None,
    llm_client: MultiProviderLLMClient | None = None,
) -> LLMResult[OwnerCommandOutput]:
    """Parse an operational WhatsApp message from the business owner."""
    client = llm_client or get_llm_client()
    payload = {
        "business_name": tenant.business_name,
        "timezone": tenant.timezone or "Asia/Kolkata",
        "current_time_iso": now_iso or datetime.now(timezone.utc).isoformat(),
        "owner_message": command_text,
    }
    return await client.generate_structured(
        tier="reasoning",
        system_prompt=OWNER_COMMAND_SYSTEM_PROMPT,
        user_prompt=json.dumps(payload, ensure_ascii=False),
        response_schema=OwnerCommandOutput,
        temperature=0.1,
    )


async def execute_owner_command(
    db: AsyncSession,
    *,
    tenant: Tenant,
    command: OwnerCommandOutput,
    gcal_service: GoogleCalendarService | None = None,
    ingest_fn: Any | None = None,
) -> OwnerCommandExecutionResult:
    """Execute a parsed owner command against Google Calendar, knowledge_chunks, or leads."""
    if command.command_type == "block_calendar":
        if not command.start_iso or not command.end_iso:
            return OwnerCommandExecutionResult(
                command_type="block_calendar",
                executed=False,
                confirmation_reply="Could not determine start/end time to block on calendar.",
            )
        cal = gcal_service or GoogleCalendarService()
        event_id: str | None = None
        try:
            if not tenant.gcal_access_token:
                raise CalendarNotConnectedError("Google Calendar not connected.")
            created = await cal.insert_event(
                access_token=tenant.gcal_access_token,
                calendar_id=tenant.gcal_calendar_id or "primary",
                summary=f"BLOCKED — {tenant.business_name}",
                description=command.note_content or "Blocked via WhatsApp owner command.",
                start_iso=command.start_iso,
                end_iso=command.end_iso,
                timezone=tenant.timezone or "Asia/Kolkata",
            )
            event_id = created.event_id
        except CalendarNotConnectedError:
            event_id = None

        chunks_created = 0
        if command.note_content:
            ingester = ingest_fn or ingest_text
            chunks = await ingester(
                db,
                tenant_id=tenant.id,
                text=command.note_content,
                source_type="owner_command",
                source_label="owner_whatsapp_command",
            )
            chunks_created = len(chunks)

        return OwnerCommandExecutionResult(
            command_type="block_calendar",
            executed=bool(event_id or chunks_created),
            confirmation_reply=command.owner_confirmation_reply,
            gcal_event_id=event_id,
            chunks_created=chunks_created,
        )

    if command.command_type == "update_note" and command.note_content:
        ingester = ingest_fn or ingest_text
        chunks = await ingester(
            db,
            tenant_id=tenant.id,
            text=command.note_content,
            source_type="owner_command",
            source_label="owner_whatsapp_note",
        )
        return OwnerCommandExecutionResult(
            command_type="update_note",
            executed=True,
            confirmation_reply=command.owner_confirmation_reply,
            chunks_created=len(chunks),
        )

    if command.command_type == "resume_lead" and command.target_customer_phone:
        stmt = select(Lead).where(
            Lead.tenant_id == tenant.id,
            Lead.customer_phone == command.target_customer_phone,
        )
        lead = (await db.execute(stmt)).scalar_one_or_none()
        if lead is None:
            return OwnerCommandExecutionResult(
                command_type="resume_lead",
                executed=False,
                confirmation_reply=f"No lead found for {command.target_customer_phone}.",
            )
        if lead.state == LeadState.ESCALATED:
            transition_lead(lead, LeadState.QUALIFYING, owner_resolved=True)
            await db.flush()
        return OwnerCommandExecutionResult(
            command_type="resume_lead",
            executed=True,
            confirmation_reply=command.owner_confirmation_reply,
            resumed_lead_id=str(lead.id),
        )

    return OwnerCommandExecutionResult(
        command_type=command.command_type,
        executed=False,
        confirmation_reply=command.owner_confirmation_reply,
    )
