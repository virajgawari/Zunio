"""Tests for Task 3.1: Meta WhatsApp Cloud API Webhook & Embedded Signup v4."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.webhooks_whatsapp import get_orchestrator_fn, get_whatsapp_client
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import (
    AutomationMode,
    Lead,
    LeadState,
    Message,
    MessageDirection,
    PlanStatus,
    Tenant,
)
from app.core.orchestrator import OrchestratorResult
from app.main import create_app
from app.services.whatsapp_v4 import (
    WhatsAppCloudClient,
    compute_hub_signature,
    parse_webhook_messages,
)


def _sample_meta_payload(*, wamid: str = "wamid.test.001", text: str = "Teeth scaling price?") -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "215589313241560883",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "15551797781",
                                "phone_number_id": "7794189252778687",
                            },
                            "contacts": [
                                {"profile": {"name": "Priya Sharma"}, "wa_id": "919820012345"}
                            ],
                            "messages": [
                                {
                                    "from": "919820012345",
                                    "id": wamid,
                                    "timestamp": "1758254144",
                                    "text": {"body": text},
                                    "type": "text",
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }


class _FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalar_one_or_none(self) -> Any:
        return self._items[0] if self._items else None

    def scalar_one(self) -> Any:
        return self._items[0] if self._items else None

    def scalars(self) -> _FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._items)


class _InMemoryAsyncDB:
    """Minimal in-memory SQLAlchemy AsyncSession stand-in for webhook router tests."""

    def __init__(self, tenant: Tenant) -> None:
        self.tenant = tenant
        self.leads: list[Lead] = []
        self.messages: list[Message] = []
        self.commits = 0

    def add(self, obj: object) -> None:
        if isinstance(obj, Lead):
            self.leads.append(obj)
        elif isinstance(obj, Message):
            self.messages.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        self.commits += 1

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        params = stmt.compile().params
        if "usage_logs" in sql.lower() or "sum(" in sql.lower():
            return _FakeResult([0])
        if "FROM tenants" in sql:
            phone_id = next(iter(params.values()), None)
            matches = [self.tenant] if self.tenant.whatsapp_phone_id == phone_id else []
            return _FakeResult(matches)
        if "FROM messages" in sql and "whatsapp_msg_id" in sql:
            wamid = [v for k, v in params.items() if "whatsapp_msg_id" in k]
            target_wamid = wamid[0] if wamid else None
            matches = [m.id for m in self.messages if m.whatsapp_msg_id == target_wamid]
            return _FakeResult(matches)
        if "FROM leads" in sql:
            phone = [v for k, v in params.items() if "customer_phone" in k]
            target_phone = phone[0] if phone else None
            matches = [l for l in self.leads if l.customer_phone == target_phone]
            return _FakeResult(matches)
        if "FROM messages" in sql:
            return _FakeResult(list(self.messages))
        return _FakeResult([])


class _FakeWhatsAppClient:
    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []
        self.typing_calls: list[dict[str, str]] = []

    async def send_text_message(
        self, *, phone_number_id: str, access_token: str, to_phone: str, body: str
    ) -> str:
        self.sent.append(
            {"phone_number_id": phone_number_id, "to_phone": to_phone, "body": body}
        )
        return f"wamid.out.{len(self.sent)}"

    async def send_typing_indicator(
        self, *, phone_number_id: str, access_token: str, message_id: str
    ) -> bool:
        self.typing_calls.append(
            {"phone_number_id": phone_number_id, "message_id": message_id}
        )
        return True


def _make_tenant(*, mode: AutomationMode = AutomationMode.AUTOPILOT) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name="Glow Dental Clinic",
        owner_name="Dr. Mehta",
        owner_email="mehta@glowdental.in",
        owner_whatsapp_phone="+919820000001",
        whatsapp_phone_id="7794189252778687",
        whatsapp_access_token="EAAB-test-token",
        automation_mode=mode,
        plan_status=PlanStatus.ACTIVE,
    )


def _test_settings() -> Settings:
    return Settings(
        whatsapp_enabled=True,
        whatsapp_verify_token="my-verify-token",
        whatsapp_app_secret="super-secret-app-key",
        whatsapp_app_id="123456789",
    )


def test_parse_webhook_messages_extracts_text_and_contact() -> None:
    msgs = parse_webhook_messages(_sample_meta_payload())
    assert len(msgs) == 1
    assert msgs[0].phone_number_id == "7794189252778687"
    assert msgs[0].customer_phone == "919820012345"
    assert msgs[0].customer_name == "Priya Sharma"
    assert msgs[0].whatsapp_msg_id == "wamid.test.001"
    assert msgs[0].text_body == "Teeth scaling price?"


def test_webhook_get_verification_challenge() -> None:
    app = create_app()
    app.dependency_overrides[get_settings] = _test_settings
    client = TestClient(app)

    ok = client.get(
        "/api/webhooks/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "my-verify-token",
            "hub.challenge": "987654321",
        },
    )
    assert ok.status_code == 200
    assert ok.text == "987654321"

    bad = client.get(
        "/api/webhooks/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "wrong-token",
            "hub.challenge": "987654321",
        },
    )
    assert bad.status_code == 403


def test_webhook_post_rejects_invalid_hmac_signature() -> None:
    app = create_app()
    tenant = _make_tenant()
    fake_db = _InMemoryAsyncDB(tenant)

    async def override_db():
        yield fake_db

    app.dependency_overrides[get_settings] = _test_settings
    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)

    raw = json.dumps(_sample_meta_payload()).encode("utf-8")
    resp = client.post(
        "/api/webhooks/whatsapp",
        content=raw,
        headers={"X-Hub-Signature-256": "sha256=deadbeef", "Content-Type": "application/json"},
    )
    assert resp.status_code == 401


def test_webhook_post_autopilot_flow_and_deduplication() -> None:
    app = create_app()
    tenant = _make_tenant(mode=AutomationMode.AUTOPILOT)
    fake_db = _InMemoryAsyncDB(tenant)
    fake_wa = _FakeWhatsAppClient()

    async def override_db():
        yield fake_db

    async def fake_orchestrator(db, *, tenant, lead, message_text, recent_history, escalation_hook):
        out_msg = Message(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            lead_id=lead.id,
            direction=MessageDirection.OUTBOUND,
            content="Teeth Scaling is ₹1500. Would you like to book?",
            agent_name="2_rag",
            critic_verdict="approved",
        )
        db.add(out_msg)
        lead.state = LeadState.QUALIFYING
        return OrchestratorResult(
            status="replied",
            reply_text=out_msg.content,
            lead_state=LeadState.QUALIFYING,
            critic_verdict="approved",
            outbound_message=out_msg,
        )

    app.dependency_overrides[get_settings] = _test_settings
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_whatsapp_client] = lambda: fake_wa
    app.dependency_overrides[get_orchestrator_fn] = lambda: fake_orchestrator
    client = TestClient(app)

    raw = json.dumps(_sample_meta_payload(wamid="wamid.dup.1")).encode("utf-8")
    sig = compute_hub_signature(raw, "super-secret-app-key")
    headers = {"X-Hub-Signature-256": sig, "Content-Type": "application/json"}

    # First delivery processes and sends outbound reply
    first = client.post("/api/webhooks/whatsapp", content=raw, headers=headers)
    assert first.status_code == 200
    body1 = first.json()
    assert body1["processed"] == 1
    assert body1["deduplicated"] == 0
    assert body1["outcomes"][0]["delivered"] is True
    assert len(fake_wa.sent) == 1
    assert "₹1500" in fake_wa.sent[0]["body"]
    assert fake_wa.typing_calls == [
        {"phone_number_id": "7794189252778687", "message_id": "wamid.dup.1"}
    ]

    # Duplicate webhook with identical wamid is idempotently deduplicated
    second = client.post("/api/webhooks/whatsapp", content=raw, headers=headers)
    assert second.status_code == 200
    body2 = second.json()
    assert body2["processed"] == 0
    assert body2["deduplicated"] == 1
    assert len(fake_wa.sent) == 1


def test_webhook_post_draft_mode_does_not_send_to_whatsapp() -> None:
    app = create_app()
    tenant = _make_tenant(mode=AutomationMode.DRAFT)
    fake_db = _InMemoryAsyncDB(tenant)
    fake_wa = _FakeWhatsAppClient()

    async def override_db():
        yield fake_db

    async def fake_orchestrator(db, *, tenant, lead, message_text, recent_history, escalation_hook):
        draft_msg = Message(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            lead_id=lead.id,
            direction=MessageDirection.DRAFT,
            content="Draft reply for owner review.",
            agent_name="2_rag",
            critic_verdict="approved",
        )
        db.add(draft_msg)
        lead.state = LeadState.QUALIFYING
        return OrchestratorResult(
            status="replied",
            reply_text=draft_msg.content,
            lead_state=LeadState.QUALIFYING,
            critic_verdict="approved",
            outbound_message=draft_msg,
        )

    app.dependency_overrides[get_settings] = _test_settings
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_whatsapp_client] = lambda: fake_wa
    app.dependency_overrides[get_orchestrator_fn] = lambda: fake_orchestrator
    client = TestClient(app)

    raw = json.dumps(_sample_meta_payload(wamid="wamid.draft.1")).encode("utf-8")
    sig = compute_hub_signature(raw, "super-secret-app-key")
    resp = client.post(
        "/api/webhooks/whatsapp",
        content=raw,
        headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"},
    )
    assert resp.status_code == 200
    assert resp.json()["outcomes"][0]["delivered"] is False
    assert resp.json()["outcomes"][0]["mode"] == "draft"
    assert len(fake_wa.sent) == 0
    assert len(fake_wa.typing_calls) == 0


@pytest.mark.asyncio
async def test_embedded_signup_code_exchange_and_subscription() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/oauth/access_token"):
            assert request.url.params["code"] == "meta_auth_code_xyz"
            return httpx.Response(200, json={"access_token": "EAAB_perm_token"})
        if request.url.path.endswith("/waba_123/subscribed_apps"):
            assert request.headers["Authorization"] == "Bearer EAAB_perm_token"
            return httpx.Response(200, json={"success": True})
        raise AssertionError(f"Unexpected URL {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = WhatsAppCloudClient(settings=_test_settings(), http_client=http_client)
        res = await client.exchange_embedded_signup_code(
            code="meta_auth_code_xyz", waba_id="waba_123", phone_number_id="phone_456"
        )

    assert res.access_token == "EAAB_perm_token"
    assert res.waba_id == "waba_123"
    assert res.phone_number_id == "phone_456"
    assert res.subscribed_webhook is True


@pytest.mark.asyncio
async def test_send_typing_indicator_posts_read_and_typing_payload() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"success": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = WhatsAppCloudClient(settings=_test_settings(), http_client=http_client)
        ok = await client.send_typing_indicator(
            phone_number_id="phone_456",
            access_token="EAAB_perm_token",
            message_id="wamid.inbound.001",
        )

    assert ok is True
    assert captured["url"].endswith("/phone_456/messages")
    assert captured["auth"] == "Bearer EAAB_perm_token"
    assert captured["body"] == {
        "messaging_product": "whatsapp",
        "status": "read",
        "message_id": "wamid.inbound.001",
        "typing_indicator": {"type": "text"},
    }


def test_format_for_whatsapp_strips_markdown_artifacts() -> None:
    from app.services.whatsapp_v4 import format_for_whatsapp

    raw = (
        "### Pricing Plans\n"
        "* **Starter Plan**: ₹1,999/mo\n"
        "- __Growth Plan__: ₹4,999/mo\n\n\n"
        "Book via [Live Queue](https://zeroleak-nu.vercel.app/q/zeroleak)\n"
    )
    formatted = format_for_whatsapp(raw)
    assert "**" not in formatted
    assert "###" not in formatted
    assert "\n\n\n" not in formatted
    assert not formatted.endswith("\n")
    assert "*Pricing Plans*" in formatted
    assert "• *Starter Plan*: ₹1,999/mo" in formatted
    assert "• *Growth Plan*: ₹4,999/mo" in formatted
    assert "Live Queue: https://zeroleak-nu.vercel.app/q/zeroleak" in formatted

