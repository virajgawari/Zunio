"""Owner email notifications via the Resend HTTP API (Task 7.2).

Email content is built synchronously from ORM objects (while the DB session is live);
delivery is fail-soft so a mail outage never breaks a customer chat turn.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from app.core.config import Settings
from app.core.models import Appointment, Lead, Tenant
from app.core.phone import effective_contact_phone
from app.services.usage import record_usage

logger = logging.getLogger(__name__)

RESEND_API_URL = "https://api.resend.com/emails"


@dataclass(frozen=True, slots=True)
class OwnerEmail:
    to: str
    subject: str
    body: str


def email_configured(settings: Settings) -> bool:
    return bool(settings.resend_api_key.strip() and settings.notify_from_email.strip())


def _fmt_local(dt: datetime, tz_name: str | None) -> str:
    try:
        tz = ZoneInfo(tz_name or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        tz = ZoneInfo("Asia/Kolkata")
    return dt.astimezone(tz).strftime("%a %d %b %Y, %I:%M %p")


def _customer_lines(lead: Lead) -> list[str]:
    phone = effective_contact_phone(lead)
    return [
        f"Customer: {lead.customer_name or 'Not provided'}",
        f"Mobile: {phone or 'Not provided'}",
    ]


def build_booking_email(*, tenant: Tenant, lead: Lead, appointment: Appointment) -> OwnerEmail:
    when = _fmt_local(appointment.start_time, tenant.timezone)
    lines = [
        f"New appointment booked for {tenant.business_name}.",
        "",
        f"Service: {appointment.service_name}",
        f"When: {when}",
        *_customer_lines(lead),
    ]
    if appointment.quoted_price is not None:
        lines.append(f"Quoted price: {appointment.currency} {float(appointment.quoted_price):,.0f}")
    if appointment.notes:
        lines.append(appointment.notes)
    lines += ["", "Booked automatically by your AI assistant."]
    name = lead.customer_name or "a customer"
    return OwnerEmail(
        to=tenant.owner_email,
        subject=f"New booking: {appointment.service_name} — {when} ({name})",
        body="\n".join(lines),
    )


def build_escalation_email(
    *, tenant: Tenant, lead: Lead, reason: str, last_customer_message: str | None = None
) -> OwnerEmail:
    lines = [
        f"A customer chat for {tenant.business_name} needs your attention.",
        "",
        *_customer_lines(lead),
    ]
    if lead.interested_service:
        lines.append(f"Service: {lead.interested_service}")
    lines.append(f"Reason: {reason}")
    if last_customer_message:
        snippet = last_customer_message.strip()
        if len(snippet) > 300:
            snippet = snippet[:297] + "..."
        lines.append(f'Last message: "{snippet}"')
    lines += ["", "AI replies are paused for this customer until you resume them in your inbox."]
    return OwnerEmail(
        to=tenant.owner_email,
        subject=f"Action needed: customer chat escalated ({lead.customer_name or 'web visitor'})",
        body="\n".join(lines),
    )


def build_password_reset_email(*, tenant: Tenant, reset_url: str) -> OwnerEmail:
    lines = [
        f"Hi {tenant.owner_name or 'there'},",
        "",
        "We received a request to reset the password for your account.",
        "Open this link to choose a new password (valid for 30 minutes, works once):",
        "",
        reset_url,
        "",
        "If you didn't ask for this, you can safely ignore this email; your password won't change.",
    ]
    return OwnerEmail(
        to=tenant.owner_email,
        subject="Reset your password",
        body="\n".join(lines),
    )


def build_staff_invite_email(
    *,
    tenant: Tenant,
    staff_name: str,
    staff_email: str,
    staff_role: str,
    invite_url: str,
) -> OwnerEmail:
    role_label = "Receptionist" if staff_role == "receptionist" else "Admin"
    portal_note = (
        "You will use this account to sign in to ZeroLeak Desk (/desk)."
        if staff_role == "receptionist"
        else "You will use this account to sign in to the Business Dashboard (/dashboard)."
    )
    lines = [
        f"Hi {staff_name or 'there'},",
        "",
        f"{tenant.business_name} invited you to join ZeroLeak as a {role_label}.",
        portal_note,
        "",
        "Open this link to set your password and activate your account (valid for 72 hours, works once):",
        "",
        invite_url,
        "",
        "If you weren't expecting this invitation, you can safely ignore this email.",
    ]
    return OwnerEmail(
        to=staff_email,
        subject=f"You're invited to {tenant.business_name} on ZeroLeak ({role_label})",
        body="\n".join(lines),
    )


def build_staff_password_reset_email(
    *,
    tenant: Tenant,
    staff_name: str,
    staff_email: str,
    staff_role: str,
    reset_url: str,
) -> OwnerEmail:
    role_label = "Receptionist" if staff_role == "receptionist" else "Admin"
    lines = [
        f"Hi {staff_name or 'there'},",
        "",
        f"An owner or admin at {tenant.business_name} approved a password reset for your ZeroLeak {role_label} account.",
        "",
        "Open this link to choose a new password (valid for 72 hours, works once):",
        "",
        reset_url,
        "",
        "If you didn't request this reset, please contact your business owner or admin.",
    ]
    return OwnerEmail(
        to=staff_email,
        subject=f"Reset your {tenant.business_name} password on ZeroLeak ({role_label})",
        body="\n".join(lines),
    )


async def send_owner_email(
    email: OwnerEmail,
    *,
    settings: Settings,
    http_client: httpx.AsyncClient | None = None,
) -> bool:
    """POST the email to Resend. Returns True on success; never raises."""
    if not email_configured(settings) or not email.to:
        return False
    payload = {
        "from": settings.notify_from_email,
        "to": [email.to],
        "subject": email.subject,
        "text": email.body,
    }
    headers = {"Authorization": f"Bearer {settings.resend_api_key}"}
    started = time.monotonic()
    try:
        if http_client is not None:
            resp = await http_client.post(RESEND_API_URL, json=payload, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(RESEND_API_URL, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("Owner email delivery failed (non-fatal): %s", exc)
        await record_usage(
            kind="email",
            provider="resend",
            success=False,
            error=str(exc),
            latency_ms=int((time.monotonic() - started) * 1000),
        )
        return False
    latency_ms = int((time.monotonic() - started) * 1000)
    if resp.status_code >= 400:
        logger.warning(
            "Owner email rejected by Resend (non-fatal): HTTP %s %s",
            resp.status_code,
            resp.text[:300],
        )
        await record_usage(
            kind="email",
            provider="resend",
            success=False,
            error=f"HTTP {resp.status_code}: {resp.text[:200]}",
            latency_ms=latency_ms,
        )
        return False
    await record_usage(kind="email", provider="resend", latency_ms=latency_ms)
    return True
