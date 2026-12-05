"""Owner WhatsApp Escalation Alert service (Task 2.4)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.core.models import Lead, LeadState, Tenant
from app.core.state_machine import transition_lead

GRAPH_API_BASE = "https://graph.facebook.com"


class EscalationDeliveryError(RuntimeError):
    """Raised when Meta WhatsApp Cloud API returns an error delivering an escalation ping."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(f"WhatsApp escalation delivery HTTP {status_code}: {message}")
        self.status_code = status_code


@dataclass(slots=True)
class EscalationAlertResult:
    delivered: bool
    owner_phone: str
    wa_me_link: str
    alert_text: str
    payload: dict[str, Any]
    whatsapp_message_id: str | None = None


def normalize_wa_phone(phone: str) -> str:
    """Strip non-digits so phone is ready for Meta Cloud API `to` and `wa.me/<digits>`."""
    return re.sub(r"\D+", "", phone or "")


def build_wa_me_link(customer_phone: str) -> str:
    digits = normalize_wa_phone(customer_phone)
    return f"https://wa.me/{digits}"


def format_owner_escalation_alert(
    *,
    tenant: Tenant,
    lead: Lead,
    reason: str,
    last_customer_message: str | None = None,
) -> str:
    """Format a crisp WhatsApp escalation ping with 1-tap wa.me customer takeover link."""
    customer_label = lead.customer_name or "Unknown Customer"
    wa_link = build_wa_me_link(lead.customer_phone)
    lines = [
        f"🚨 Escalation Alert — {tenant.business_name}",
        f"Customer: {customer_label} ({lead.customer_phone})",
    ]
    if lead.interested_service:
        lines.append(f"Service: {lead.interested_service}")
    lines.append(f"Reason: {reason}")
    if last_customer_message:
        snippet = last_customer_message.strip()
        if len(snippet) > 220:
            snippet = snippet[:217] + "..."
        lines.append(f'Last message: "{snippet}"')
    lines.append(f"👉 Reply directly: {wa_link}")
    lines.append("AI replies are paused for this lead until you resume.")
    return "\n".join(lines)


def build_whatsapp_text_payload(*, to_phone: str, body: str) -> dict[str, Any]:
    """Build Meta WhatsApp Cloud API non-template text message payload."""
    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": normalize_wa_phone(to_phone),
        "type": "text",
        "text": {
            "preview_url": False,
            "body": body,
        },
    }


async def send_owner_escalation_alert(
    *,
    tenant: Tenant,
    lead: Lead,
    reason: str,
    last_customer_message: str | None = None,
    http_client: httpx.AsyncClient | None = None,
    settings: Settings | None = None,
) -> EscalationAlertResult:
    """Ensure lead is ESCALATED and send instant WhatsApp alert to tenant.owner_whatsapp_phone."""
    if lead.state != LeadState.ESCALATED:
        transition_lead(lead, LeadState.ESCALATED, escalation_reason=reason)
    elif reason and not lead.escalation_reason:
        lead.escalation_reason = reason

    wa_link = build_wa_me_link(lead.customer_phone)
    alert_text = format_owner_escalation_alert(
        tenant=tenant,
        lead=lead,
        reason=reason,
        last_customer_message=last_customer_message,
    )
    owner_digits = normalize_wa_phone(tenant.owner_whatsapp_phone)
    payload = build_whatsapp_text_payload(to_phone=owner_digits, body=alert_text)

    if not tenant.whatsapp_phone_id or not tenant.whatsapp_access_token:
        return EscalationAlertResult(
            delivered=False,
            owner_phone=owner_digits,
            wa_me_link=wa_link,
            alert_text=alert_text,
            payload=payload,
            whatsapp_message_id=None,
        )

    cfg = settings or get_settings()
    url = f"{GRAPH_API_BASE}/{cfg.whatsapp_api_version}/{tenant.whatsapp_phone_id}/messages"
    headers = {
        "Authorization": f"Bearer {tenant.whatsapp_access_token}",
        "Content-Type": "application/json",
    }

    if http_client is not None:
        resp = await http_client.post(url, headers=headers, json=payload)
    else:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, headers=headers, json=payload)

    if resp.status_code >= 400:
        raise EscalationDeliveryError(resp.status_code, resp.text[:300])

    body = resp.json()
    messages = body.get("messages") or []
    wamid = str(messages[0]["id"]) if messages and "id" in messages[0] else None

    return EscalationAlertResult(
        delivered=True,
        owner_phone=owner_digits,
        wa_me_link=wa_link,
        alert_text=alert_text,
        payload=payload,
        whatsapp_message_id=wamid,
    )
