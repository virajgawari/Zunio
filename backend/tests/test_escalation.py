"""Tests for Task 2.4: Owner WhatsApp Escalation Alert."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest

from app.core.models import Lead, LeadState, PlanStatus, Tenant
from app.services.escalation import (
    EscalationDeliveryError,
    build_wa_me_link,
    format_owner_escalation_alert,
    send_owner_escalation_alert,
)


def _make_tenant(*, connected: bool = True) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name="Glow Dental Clinic",
        owner_name="Dr. Mehta",
        owner_email="mehta@glowdental.in",
        owner_whatsapp_phone="+91 98200-00001",
        whatsapp_phone_id="7794189252778687" if connected else None,
        whatsapp_access_token="EAAB-test-permanent-token" if connected else None,
        plan_status=PlanStatus.ACTIVE,
    )


def _make_lead(tenant_id: uuid.UUID, *, state: LeadState = LeadState.QUALIFYING) -> Lead:
    return Lead(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        customer_phone="+91 98200 12345",
        customer_name="Priya Sharma",
        interested_service="Teeth Scaling",
        state=state,
    )


def test_build_wa_me_link_strips_formatting() -> None:
    assert build_wa_me_link("+91 98200-12345") == "https://wa.me/919820012345"


def test_format_owner_escalation_alert_contains_summary_and_wa_link() -> None:
    tenant = _make_tenant()
    lead = _make_lead(tenant.id, state=LeadState.ESCALATED)
    text = format_owner_escalation_alert(
        tenant=tenant,
        lead=lead,
        reason="Customer requested 50% discount",
        last_customer_message="Please give me 50% off on scaling",
    )

    assert "Glow Dental Clinic" in text
    assert "Priya Sharma" in text
    assert "Teeth Scaling" in text
    assert "50% discount" in text
    assert "https://wa.me/919820012345" in text
    assert "AI replies are paused" in text


@pytest.mark.asyncio
async def test_send_owner_escalation_alert_posts_to_meta_cloud_api_and_sets_escalated() -> None:
    captured: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path.endswith("/7794189252778687/messages")
        assert request.headers["Authorization"] == "Bearer EAAB-test-permanent-token"
        body = json.loads(request.content.decode("utf-8"))
        captured.append(body)
        return httpx.Response(200, json={"messages": [{"id": "wamid.alert.12345"}]})

    tenant = _make_tenant(connected=True)
    lead = _make_lead(tenant.id, state=LeadState.QUALIFYING)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await send_owner_escalation_alert(
            tenant=tenant,
            lead=lead,
            reason="Customer angry about wait time",
            last_customer_message="This is unacceptable!",
            http_client=client,
        )

    assert lead.state == LeadState.ESCALATED
    assert lead.escalation_reason == "Customer angry about wait time"
    assert result.delivered is True
    assert result.whatsapp_message_id == "wamid.alert.12345"
    assert result.owner_phone == "919820000001"
    assert result.wa_me_link == "https://wa.me/919820012345"
    assert len(captured) == 1
    assert captured[0]["messaging_product"] == "whatsapp"
    assert captured[0]["to"] == "919820000001"
    assert "https://wa.me/919820012345" in captured[0]["text"]["body"]  # type: ignore[index]


@pytest.mark.asyncio
async def test_send_owner_escalation_alert_graceful_when_whatsapp_not_connected() -> None:
    tenant = _make_tenant(connected=False)
    lead = _make_lead(tenant.id, state=LeadState.NEW)

    result = await send_owner_escalation_alert(
        tenant=tenant,
        lead=lead,
        reason="Missing rate card price",
    )

    assert lead.state == LeadState.ESCALATED
    assert result.delivered is False
    assert result.whatsapp_message_id is None
    assert "https://wa.me/919820012345" in result.alert_text


@pytest.mark.asyncio
async def test_send_owner_escalation_alert_raises_on_meta_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Invalid OAuth access token"}})

    tenant = _make_tenant(connected=True)
    lead = _make_lead(tenant.id, state=LeadState.ESCALATED)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(EscalationDeliveryError):
            await send_owner_escalation_alert(
                tenant=tenant,
                lead=lead,
                reason="Test failure",
                http_client=client,
            )
