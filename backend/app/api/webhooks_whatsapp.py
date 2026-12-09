"""Meta WhatsApp Cloud API Webhook routes (GET verification + POST inbound handler)."""

from __future__ import annotations

import hmac
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.schemas import ChatTurn
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import (
    AutomationMode,
    Lead,
    LeadState,
    Message,
    MessageDirection,
    Tenant,
)
from app.core.orchestrator import OrchestratorResult, process_inbound_message
from app.core.rate_limit import check_monthly_token_cap, rate_limiter
from app.core.security import decrypt_token
from app.core.state_machine import BillingInactiveError
from app.services.attachments import attachments_as_text
from app.services.escalation import EscalationDeliveryError, send_owner_escalation_alert
from app.services.notify import build_booking_email, email_configured, send_owner_email
from app.services.usage import usage_context
from app.services.whatsapp_v4 import (
    WhatsAppCloudClient,
    parse_webhook_messages,
    verify_webhook_signature,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/webhooks/whatsapp", tags=["whatsapp"])

OrchestratorCallable = Callable[..., Awaitable[OrchestratorResult]]


def get_whatsapp_client() -> WhatsAppCloudClient:
    return WhatsAppCloudClient()


def get_orchestrator_fn() -> OrchestratorCallable:
    return process_inbound_message


@router.get("", response_class=PlainTextResponse)
async def verify_whatsapp_webhook(
    hub_mode: str | None = Query(default=None, alias="hub.mode"),
    hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
    settings: Settings = Depends(get_settings),
) -> PlainTextResponse:
    """Handle Meta WhatsApp webhook verification handshake."""
    expected_token = (settings.whatsapp_verify_token or "").strip()
    if (
        hub_mode == "subscribe"
        and expected_token
        and hub_verify_token is not None
        and hmac.compare_digest(hub_verify_token, expected_token)
        and hub_challenge is not None
    ):
        return PlainTextResponse(content=hub_challenge, status_code=status.HTTP_200_OK)

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Webhook verification failed.",
    )


async def _load_recent_history(
    db: AsyncSession, *, tenant_id: uuid.UUID, lead_id: uuid.UUID, limit: int = 8
) -> list[ChatTurn]:
    stmt = (
        select(Message)
        .where(Message.tenant_id == tenant_id, Message.lead_id == lead_id)
        .order_by(Message.created_at.desc())
        .limit(limit)
    )
    rows = list((await db.execute(stmt)).scalars().all())
    rows.reverse()
    turns: list[ChatTurn] = []
    for row in rows:
        role = "customer" if row.direction == MessageDirection.INBOUND else "assistant"
        turns.append(ChatTurn(role=role, content=row.content))
    return turns


def _log_status_events(payload: dict[str, Any]) -> None:
    """Log Meta delivery status events (sent/delivered/read/failed) with error codes."""
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            for st in (change.get("value") or {}).get("statuses") or []:
                recipient = str(st.get("recipient_id") or "")
                masked = f"***{recipient[-4:]}" if recipient else "?"
                errors = st.get("errors") or []
                if errors:
                    logger.warning(
                        "WhatsApp status FAILED wamid=%s to=%s status=%s errors=%s",
                        st.get("id"),
                        masked,
                        st.get("status"),
                        [
                            {"code": e.get("code"), "title": e.get("title"), "msg": e.get("message")}
                            for e in errors
                        ],
                    )
                else:
                    logger.info(
                        "WhatsApp status wamid=%s to=%s status=%s",
                        st.get("id"),
                        masked,
                        st.get("status"),
                    )


@router.post("")
async def receive_whatsapp_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
    wa_client: WhatsAppCloudClient = Depends(get_whatsapp_client),
    orchestrator_fn: OrchestratorCallable = Depends(get_orchestrator_fn),
) -> dict[str, Any]:
    """Validate HMAC signature, deduplicate wamid, run orchestrator, and deliver reply."""
    if not settings.whatsapp_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="WhatsApp integration is disabled.",
        )

    raw_body = await request.body()
    app_secret = (settings.whatsapp_app_secret or "").strip()
    if settings.is_auth_enforced and (not app_secret or app_secret.startswith("your-")):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WhatsApp webhook secret is not configured.",
        )
    if app_secret and not app_secret.startswith("your-"):
        signature = request.headers.get("X-Hub-Signature-256")
        if not verify_webhook_signature(raw_body, signature, app_secret):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid X-Hub-Signature-256 signature.",
            )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload."
        ) from exc

    _log_status_events(payload)
    inbound_messages = parse_webhook_messages(payload)[:25]
    processed = 0
    deduplicated = 0
    skipped = 0
    outcomes: list[dict[str, Any]] = []

    for inbound in inbound_messages:
        # 1. Resolve tenant strictly by whatsapp_phone_id
        tenant_stmt = select(Tenant).where(Tenant.whatsapp_phone_id == inbound.phone_number_id)
        tenant = (await db.execute(tenant_stmt)).scalar_one_or_none()
        if tenant is None:
            skipped += 1
            continue

        # 2. Idempotent deduplication by (tenant_id, whatsapp_msg_id)
        dup_stmt = select(Message.id).where(
            Message.tenant_id == tenant.id,
            Message.whatsapp_msg_id == inbound.whatsapp_msg_id,
        )
        if (await db.execute(dup_stmt)).scalar_one_or_none() is not None:
            deduplicated += 1
            continue

        # 2b. Per-tenant rate limit & monthly token cap check
        t_ok, _ = rate_limiter.check(
            f"wa-tenant:{tenant.id}",
            limit=settings.rate_limit_tenant_per_minute,
            window_seconds=60.0,
        )
        if not t_ok:
            skipped += 1
            continue
        within_cap, _, _ = await check_monthly_token_cap(db, tenant=tenant)
        if not within_cap:
            skipped += 1
            continue

        # 3. Resolve or create lead scoped to tenant_id
        lead_stmt = select(Lead).where(
            Lead.tenant_id == tenant.id,
            Lead.customer_phone == inbound.customer_phone,
        )
        lead = (await db.execute(lead_stmt)).scalar_one_or_none()
        if lead is None:
            lead = Lead(
                id=uuid.uuid4(),
                tenant_id=tenant.id,
                customer_phone=inbound.customer_phone,
                customer_name=inbound.customer_name,
                state=LeadState.NEW,
                proposed_slots=[],
            )
            db.add(lead)
            await db.flush()
        elif inbound.customer_name and not lead.customer_name:
            lead.customer_name = inbound.customer_name

        history = await _load_recent_history(db, tenant_id=tenant.id, lead_id=lead.id)

        bounded_text = inbound.text_body[:2000]

        # 4. Persist inbound message
        inbound_row = Message(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            lead_id=lead.id,
            direction=MessageDirection.INBOUND,
            content=bounded_text,
            whatsapp_msg_id=inbound.whatsapp_msg_id,
        )
        db.add(inbound_row)
        await db.flush()

        # 4b. Show WhatsApp typing indicator immediately in AUTOPILOT mode (fail-soft)
        if (
            tenant.automation_mode == AutomationMode.AUTOPILOT
            and tenant.whatsapp_phone_id
            and tenant.whatsapp_access_token
            and hasattr(wa_client, "send_typing_indicator")
        ):
            try:
                await wa_client.send_typing_indicator(
                    phone_number_id=tenant.whatsapp_phone_id,
                    access_token=decrypt_token(tenant.whatsapp_access_token, settings),
                    message_id=inbound.whatsapp_msg_id,
                )
            except Exception as exc:  # noqa: BLE001 - never block reply on typing indicator failure
                logger.warning("WhatsApp typing indicator failed (non-fatal): %s", exc)

        # 5. Run deterministic multi-agent orchestrator
        async def _escalation_hook(t: Tenant, l: Lead, reason: str) -> None:
            if t.automation_mode != AutomationMode.AUTOPILOT:
                return
            try:
                await send_owner_escalation_alert(
                    tenant=t,
                    lead=l,
                    reason=reason,
                    last_customer_message=bounded_text,
                    settings=settings,
                )
            except EscalationDeliveryError as exc:
                logger.warning("Owner escalation WhatsApp alert failed (non-fatal): %s", exc)

        try:
            result = await orchestrator_fn(
                db,
                tenant=tenant,
                lead=lead,
                message_text=bounded_text,
                recent_history=history,
                escalation_hook=_escalation_hook,
            )
        except BillingInactiveError:
            skipped += 1
            continue

        # 6. Deliver outbound reply ONLY in AUTOPILOT mode
        delivered = False
        if (
            tenant.automation_mode == AutomationMode.AUTOPILOT
            and result.reply_text
            and tenant.whatsapp_phone_id
            and tenant.whatsapp_access_token
        ):
            with usage_context(tenant_id=tenant.id, lead_id=lead.id):
                sent_wamid = await wa_client.send_text_message(
                    phone_number_id=tenant.whatsapp_phone_id,
                    access_token=decrypt_token(tenant.whatsapp_access_token, settings),
                    to_phone=lead.customer_phone,
                    body="\n\n".join(
                        t for t in (result.reply_text, attachments_as_text(result.attachments)) if t
                    ),
                )
            if result.outbound_message is not None and sent_wamid:
                result.outbound_message.whatsapp_msg_id = sent_wamid
            delivered = True

        booking_email = (
            build_booking_email(tenant=tenant, lead=lead, appointment=result.appointment)
            if result.appointment is not None and email_configured(settings)
            else None
        )

        await db.commit()
        if booking_email is not None:
            background_tasks.add_task(send_owner_email, booking_email, settings=settings)
        processed += 1
        outcomes.append(
            {
                "whatsapp_msg_id": inbound.whatsapp_msg_id,
                "status": result.status,
                "lead_state": result.lead_state.value,
                "delivered": delivered,
                "mode": tenant.automation_mode.value,
            }
        )

    return {
        "status": "ok",
        "processed": processed,
        "deduplicated": deduplicated,
        "skipped": skipped,
        "outcomes": outcomes,
    }
