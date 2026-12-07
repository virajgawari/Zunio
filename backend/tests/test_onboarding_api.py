"""Tests for Task 4.1: Onboarding & Vendor Dashboard API Endpoints."""

from __future__ import annotations

import base64
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi.testclient import TestClient

from app.api.onboarding import (
    get_embed_fn,
    get_gcal_code_exchange_fn,
    get_whatsapp_client,
)
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import (
    Appointment,
    AppointmentStatus,
    AutomationMode,
    KnowledgeChunk,
    Lead,
    LeadState,
    Message,
    MessageDirection,
    PlanStatus,
    Tenant,
)
from app.core.security import decrypt_token
from app.main import create_app
from app.services.whatsapp_v4 import WhatsAppCloudClient


class _FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalar_one_or_none(self) -> Any:
        return self._items[0] if self._items else None

    def scalar_one(self) -> Any:
        return self._items[0]

    def scalars(self) -> _FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._items)


class _InMemoryOnboardingDB:
    """In-memory AsyncSession stand-in supporting onboarding + dashboard queries."""

    def __init__(self) -> None:
        self.tenants: list[Tenant] = []
        self.chunks: list[KnowledgeChunk] = []
        self.leads: list[Lead] = []
        self.messages: list[Message] = []
        self.appointments: list[Appointment] = []

    def add(self, obj: object) -> None:
        if isinstance(obj, Tenant):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.tenants.append(obj)
        elif isinstance(obj, KnowledgeChunk):
            if obj.id is None:
                obj.id = uuid.uuid4()
            if obj.created_at is None:
                obj.created_at = datetime.now(UTC)
            self.chunks.append(obj)
        elif isinstance(obj, Lead):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.leads.append(obj)
        elif isinstance(obj, Message):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.messages.append(obj)
        elif isinstance(obj, Appointment):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.appointments.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def refresh(self, _obj: object) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        params = stmt.compile().params

        if sql.startswith("UPDATE knowledge_chunks"):
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            hit = [c for c in self.chunks if c.tenant_id == tid and c.is_active]
            for c in hit:
                c.is_active = False
            res = _FakeResult([])
            res.rowcount = len(hit)  # type: ignore[attr-defined]
            return res

        if "FROM tenants" in sql:
            email = next((v for k, v in params.items() if "owner_email" in k), None)
            if email is not None:
                return _FakeResult([t for t in self.tenants if t.owner_email == email])
            tid = next((v for k, v in params.items() if k.startswith("id")), None)
            if tid is not None:
                return _FakeResult([t for t in self.tenants if t.id == tid])
            return _FakeResult(list(self.tenants))

        if "count(messages.id)" in sql.lower():
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            if "GROUP BY" in sql.upper():
                counts: dict[uuid.UUID, int] = {}
                for m in self.messages:
                    if m.tenant_id == tid:
                        counts[m.lead_id] = counts.get(m.lead_id, 0) + 1
                return _FakeResult(list(counts.items()))
            return _FakeResult([sum(1 for m in self.messages if m.tenant_id == tid)])

        if "count(" in sql.lower() and "FROM knowledge_chunks" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            return _FakeResult(
                [sum(1 for c in self.chunks if c.tenant_id == tid and c.is_active)]
            )

        if "count(appointments.id)" in sql.lower():
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            return _FakeResult(
                [
                    sum(
                        1
                        for a in self.appointments
                        if a.tenant_id == tid and a.status == AppointmentStatus.CONFIRMED
                    )
                ]
            )

        if "FROM knowledge_chunks" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            cid = next((v for k, v in params.items() if k.startswith("id")), None)
            return _FakeResult(
                [
                    c
                    for c in self.chunks
                    if c.tenant_id == tid and c.is_active and (cid is None or c.id == cid)
                ]
            )

        if "FROM leads" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            matches = [l for l in self.leads if l.tenant_id == tid]
            lid = next((v for k, v in params.items() if k.startswith("id_")), None)
            if lid is not None:
                matches = [l for l in matches if l.id == lid]
            st = next((v for k, v in params.items() if "state" in k), None)
            if st is not None:
                matches = [l for l in matches if l.state == st]
            return _FakeResult(matches)

        if "FROM messages" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            lid = next((v for k, v in params.items() if "lead_id" in k), None)
            matches = [
                m
                for m in self.messages
                if m.tenant_id == tid and (lid is None or m.lead_id == lid)
            ]
            return _FakeResult(matches)

        if "FROM appointments" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            matches = [
                a
                for a in self.appointments
                if a.tenant_id == tid and a.status == AppointmentStatus.CONFIRMED
            ]
            return _FakeResult(matches)

        return _FakeResult([])


def _fake_settings(*, integrations: bool = True) -> Settings:
    return Settings(
        gcal_enabled=integrations,
        whatsapp_enabled=integrations,
        google_client_id="test-google-client-id",
        google_client_secret="test-google-secret",
        google_redirect_uri="http://localhost:8000/api/onboarding/gcal/callback",
        whatsapp_app_id="test-wa-app",
        whatsapp_app_secret="test-wa-secret",
        secret_key="unit-test-secret-key",
    )


async def _fake_embed(texts: list[str]) -> list[list[float]]:
    return [[0.01] * 768 for _ in texts]


def _build_client(db: _InMemoryOnboardingDB, *, integrations: bool = True) -> TestClient:
    settings = _fake_settings(integrations=integrations)
    app = create_app()

    async def _override_db():
        yield db

    async def _fake_gcal_exchange(code: str, _cfg: Settings) -> dict[str, Any]:
        return {
            "access_token": f"gcal-access-{code}",
            "refresh_token": f"gcal-refresh-{code}",
            "expires_in": 3600,
        }

    def _wa_handler(request: httpx.Request) -> httpx.Response:
        if "oauth/access_token" in str(request.url):
            return httpx.Response(200, json={"access_token": "wa-live-token-xyz"})
        if "subscribed_apps" in str(request.url):
            return httpx.Response(200, json={"success": True})
        return httpx.Response(404)

    mock_wa_client = WhatsAppCloudClient(
        settings=settings,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(_wa_handler)),
    )

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_embed_fn] = lambda: _fake_embed
    app.dependency_overrides[get_gcal_code_exchange_fn] = lambda: _fake_gcal_exchange
    app.dependency_overrides[get_whatsapp_client] = lambda: mock_wa_client
    return TestClient(app)


def test_create_tenant_and_prevent_duplicate_email() -> None:
    db = _InMemoryOnboardingDB()
    client = _build_client(db)

    payload = {
        "business_name": "SmileCare Dental Clinic",
        "business_category": "clinic",
        "timezone": "Asia/Kolkata",
        "owner_name": "Dr. Ananya Rao",
        "owner_email": "ananya@smilecare.in",
        "owner_whatsapp_phone": "+919820012345",
    }
    res = client.post("/api/onboarding/tenants", json=payload)
    assert res.status_code == 201
    body = res.json()
    assert body["business_name"] == "SmileCare Dental Clinic"
    assert body["automation_mode"] == "draft"
    assert body["plan_status"] == "trial"
    assert body["whatsapp_connected"] is False
    assert body["gcal_connected"] is False

    # Duplicate email rejected
    dup = client.post("/api/onboarding/tenants", json=payload)
    assert dup.status_code == 409


def test_knowledge_text_ingestion_and_listing() -> None:
    db = _InMemoryOnboardingDB()
    client = _build_client(db)

    tenant = client.post(
        "/api/onboarding/tenants",
        json={
            "business_name": "Glow Salon",
            "owner_name": "Riya",
            "owner_email": "riya@glow.in",
            "owner_whatsapp_phone": "+919820011111",
        },
    ).json()
    tid = tenant["id"]

    res = client.post(
        f"/api/onboarding/tenants/{tid}/knowledge/text",
        json={
            "source_label": "Salon Rate Card 2026",
            "content": "Haircut: Rs. 500\nKeratin Treatment: Rs. 3500\nTimings: 10 AM - 8 PM",
        },
    )
    assert res.status_code == 200
    assert res.json()["chunks_created"] >= 1

    listed = client.get(f"/api/onboarding/tenants/{tid}/knowledge")
    assert listed.status_code == 200
    assert len(listed.json()) >= 1
    assert "Keratin Treatment" in listed.json()[0]["content"]


def test_upload_rejects_unsupported_mime() -> None:
    db = _InMemoryOnboardingDB()
    client = _build_client(db)
    tenant = client.post(
        "/api/onboarding/tenants",
        json={
            "business_name": "Zen Spa",
            "owner_name": "Maya",
            "owner_email": "maya@zenspa.in",
            "owner_whatsapp_phone": "+919820022222",
        },
    ).json()

    res = client.post(
        f"/api/onboarding/tenants/{tenant['id']}/knowledge/upload",
        json={
            "filename": "script.exe",
            "mime_type": "application/octet-stream",
            "content_base64": base64.b64encode(b"hello").decode(),
        },
    )
    assert res.status_code == 400


def test_gcal_oauth_start_and_callback_encrypts_tokens() -> None:
    db = _InMemoryOnboardingDB()
    client = _build_client(db)
    tenant_data = client.post(
        "/api/onboarding/tenants",
        json={
            "business_name": "Care Physio",
            "owner_name": "Dr. Kabir",
            "owner_email": "kabir@carephysio.in",
            "owner_whatsapp_phone": "+919820033333",
        },
    ).json()
    tid = tenant_data["id"]
    db.tenants[0].plan_tier = "pro"

    start_res = client.get(f"/api/onboarding/gcal/start?tenant_id={tid}")
    assert start_res.status_code == 200
    assert "accounts.google.com" in start_res.json()["auth_url"]
    assert start_res.json()["configured"] is True

    cb_res = client.get(f"/api/onboarding/gcal/callback?code=auth123&state={start_res.json()['state']}")
    assert cb_res.status_code == 200
    assert cb_res.json()["gcal_connected"] is True

    stored = db.tenants[0]
    assert stored.gcal_access_token is not None
    assert stored.gcal_access_token != "gcal-access-auth123"
    assert decrypt_token(stored.gcal_access_token, _fake_settings()) == "gcal-access-auth123"
    assert stored.gcal_refresh_token is not None
    assert decrypt_token(stored.gcal_refresh_token, _fake_settings()) == "gcal-refresh-auth123"


def test_gcal_and_whatsapp_return_403_while_coming_soon() -> None:
    db = _InMemoryOnboardingDB()
    client = _build_client(db, integrations=False)
    tid = client.post(
        "/api/onboarding/tenants",
        json={
            "business_name": "Starter Salon",
            "owner_name": "Sam",
            "owner_email": "sam@startersalon.in",
            "owner_whatsapp_phone": "+919820055555",
        },
    ).json()["id"]
    assert db.tenants[0].plan_tier == "starter"

    assert client.get(f"/api/onboarding/gcal/start?tenant_id={tid}").status_code == 403
    cb_res = client.get("/api/onboarding/gcal/callback?code=auth123&state=dummy-state")
    assert cb_res.status_code == 403
    assert db.tenants[0].gcal_access_token is None
    wa = client.post(
        f"/api/onboarding/tenants/{tid}/whatsapp/connect",
        json={"access_token": "t", "waba_id": "w", "phone_number_id": "p"},
    )
    assert wa.status_code == 403


def test_tenant_has_feature_by_tier() -> None:
    from types import SimpleNamespace

    from app.services.billing import tenant_has_feature

    assert tenant_has_feature(SimpleNamespace(plan_tier="pro"), "owner_reports") is True
    assert tenant_has_feature(SimpleNamespace(plan_tier="growth"), "owner_reports") is True
    assert tenant_has_feature(SimpleNamespace(plan_tier="starter"), "owner_reports") is False
    assert tenant_has_feature(SimpleNamespace(plan_tier="starter"), "whatsapp") is True


def test_whatsapp_v4_connect_encrypts_token() -> None:
    db = _InMemoryOnboardingDB()
    client = _build_client(db)
    tid = client.post(
        "/api/onboarding/tenants",
        json={
            "business_name": "Aura Skin",
            "owner_name": "Dr. Meera",
            "owner_email": "meera@auraskin.in",
            "owner_whatsapp_phone": "+919820044444",
        },
    ).json()["id"]

    res = client.post(
        f"/api/onboarding/tenants/{tid}/whatsapp/connect",
        json={
            "code": "meta-v4-code-99",
            "waba_id": "waba-555",
            "phone_number_id": "phone-id-777",
            "display_phone": "+91 98200 44444",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["subscribed_webhook"] is True
    assert body["whatsapp_phone_id"] == "phone-id-777"

    stored = db.tenants[0]
    assert stored.whatsapp_access_token is not None
    assert stored.whatsapp_access_token != "wa-live-token-xyz"
    assert decrypt_token(stored.whatsapp_access_token, _fake_settings()) == "wa-live-token-xyz"


def test_whatsapp_manual_token_subscribes_waba_webhook() -> None:
    db = _InMemoryOnboardingDB()
    client = _build_client(db)
    tid = client.post(
        "/api/onboarding/tenants",
        json={
            "business_name": "Manual Clinic",
            "owner_name": "Dr. Manual",
            "owner_email": "manual@clinic.in",
            "owner_whatsapp_phone": "+919820055555",
        },
    ).json()["id"]

    res = client.post(
        f"/api/onboarding/tenants/{tid}/whatsapp/connect",
        json={
            "access_token": "sys-user-token-abc",
            "waba_id": "waba-manual-1",
            "phone_number_id": "phone-manual-1",
        },
    )
    assert res.status_code == 200
    assert res.json()["subscribed_webhook"] is True
    stored = db.tenants[0]
    assert decrypt_token(stored.whatsapp_access_token, _fake_settings()) == "sys-user-token-abc"

    # No waba_id -> still saves, no subscription attempted.
    tid2 = client.post(
        "/api/onboarding/tenants",
        json={
            "business_name": "Manual Clinic 2",
            "owner_name": "Dr. Two",
            "owner_email": "manual2@clinic.in",
            "owner_whatsapp_phone": "+919820055556",
        },
    ).json()["id"]
    res2 = client.post(
        f"/api/onboarding/tenants/{tid2}/whatsapp/connect",
        json={"access_token": "tok2", "phone_number_id": "phone-manual-2"},
    )
    assert res2.status_code == 200
    assert res2.json()["subscribed_webhook"] is False


def test_dashboard_mode_toggle_overview_and_tenant_isolated_lead_log() -> None:
    db = _InMemoryOnboardingDB()
    client = _build_client(db)

    t1 = client.post(
        "/api/onboarding/tenants",
        json={
            "business_name": "Clinic One",
            "owner_name": "Owner One",
            "owner_email": "one@clinic.in",
            "owner_whatsapp_phone": "+919811111111",
        },
    ).json()
    t2 = client.post(
        "/api/onboarding/tenants",
        json={
            "business_name": "Clinic Two",
            "owner_name": "Owner Two",
            "owner_email": "two@clinic.in",
            "owner_whatsapp_phone": "+919822222222",
        },
    ).json()

    t1_uuid = uuid.UUID(t1["id"])
    t2_uuid = uuid.UUID(t2["id"])

    lead1 = Lead(
        id=uuid.uuid4(),
        tenant_id=t1_uuid,
        customer_phone="919900011111",
        customer_name="Priya",
        preferred_language="hinglish",
        state=LeadState.BOOKED,
        interested_service="Teeth Scaling",
        chaser_step=0,
        created_at=datetime.now(UTC),
    )
    lead2 = Lead(
        id=uuid.uuid4(),
        tenant_id=t2_uuid,
        customer_phone="919900022222",
        customer_name="Rohan",
        preferred_language="en",
        state=LeadState.ESCALATED,
        escalation_reason="Requested 50% discount",
        chaser_step=0,
        created_at=datetime.now(UTC),
    )
    db.add(lead1)
    db.add(lead2)
    db.add(
        Message(
            id=uuid.uuid4(),
            tenant_id=t1_uuid,
            lead_id=lead1.id,
            direction=MessageDirection.INBOUND,
            content="Scaling kitne ka hai?",
            created_at=datetime.now(UTC),
        )
    )
    db.add(
        Message(
            id=uuid.uuid4(),
            tenant_id=t1_uuid,
            lead_id=lead1.id,
            direction=MessageDirection.OUTBOUND,
            content="Teeth Scaling is Rs. 1500.",
            agent_name="agent_2_rag",
            critic_verdict="approved",
            created_at=datetime.now(UTC),
        )
    )

    # Toggle automation mode to autopilot
    mode_res = client.patch(
        f"/api/dashboard/{t1['id']}/mode",
        json={"automation_mode": "autopilot"},
    )
    assert mode_res.status_code == 200
    assert mode_res.json()["automation_mode"] == "autopilot"

    # Overview stats for tenant 1 only
    ov_res = client.get(f"/api/dashboard/{t1['id']}/overview")
    assert ov_res.status_code == 200
    assert ov_res.json()["tenant"]["automation_mode"] == "autopilot"
    assert ov_res.json()["stats"]["total_leads"] == 1
    assert ov_res.json()["stats"]["booked_leads"] == 1
    assert ov_res.json()["stats"]["total_messages"] == 2

    # Lead log is strictly isolated by tenant_id
    leads_res = client.get(f"/api/dashboard/{t1['id']}/leads")
    assert leads_res.status_code == 200
    leads_data = leads_res.json()
    assert len(leads_data) == 1
    assert leads_data[0]["customer_name"] == "Priya"
    assert leads_data[0]["message_count"] == 2

    # Cross-tenant lead messages must 404
    cross_res = client.get(f"/api/dashboard/{t1['id']}/leads/{lead2.id}/messages")
    assert cross_res.status_code == 404

    # Own lead messages succeed
    msg_res = client.get(f"/api/dashboard/{t1['id']}/leads/{lead1.id}/messages")
    assert msg_res.status_code == 200
    assert len(msg_res.json()) == 2


# ---------------------------------------------------------------------------
# Task 7.4: edit / delete / replace rate-card knowledge
# ---------------------------------------------------------------------------


def _tenant_with_rate_card(client: TestClient, email: str) -> tuple[str, str]:
    tenant = client.post(
        "/api/onboarding/tenants",
        json={
            "business_name": "Glow Salon",
            "owner_name": "Riya",
            "owner_email": email,
            "owner_whatsapp_phone": "+919820011111",
        },
    ).json()
    tid = tenant["id"]
    res = client.post(
        f"/api/onboarding/tenants/{tid}/knowledge/text",
        json={"source_label": "Rate Card", "content": "Haircut: Rs. 500\nKeratin: Rs. 3500"},
    )
    assert res.status_code == 200
    return tid, res.json()["chunk_ids"][0]


def _critic_verdict(chunks: list[dict[str, Any]], draft: str) -> bool:
    from app.agents.critic_agent import enforce_critic_hard_rules
    from app.agents.schemas import CriticInput, CriticOutput, GroundingChunk

    payload = CriticInput(
        tenant_id=uuid.uuid4(),
        customer_message="How much is a haircut?",
        draft_reply=draft,
        source_agent="2_rag",
        grounding_chunks=[
            GroundingChunk(chunk_id=uuid.UUID(c["id"]), content=c["content"]) for c in chunks
        ],
    )
    out = enforce_critic_hard_rules(payload, CriticOutput(approved=True, reason="llm ok"))
    return out.approved


def test_edit_knowledge_reembeds_and_old_price_fails_critic() -> None:
    db = _InMemoryOnboardingDB()
    client = _build_client(db)
    tid, cid = _tenant_with_rate_card(client, "edit@glow.in")

    before = client.get(f"/api/onboarding/tenants/{tid}/knowledge").json()
    assert _critic_verdict(before, "A haircut is Rs. 500.") is True

    old_vec = db.chunks[0].embedding
    res = client.patch(
        f"/api/onboarding/tenants/{tid}/knowledge/{cid}",
        json={"content": "Haircut: Rs. 650\nKeratin: Rs. 3500", "source_label": "Rate Card v2"},
    )
    assert res.status_code == 200
    assert res.json()["source_label"] == "Rate Card v2"
    assert db.chunks[0].embedding is not old_vec  # re-embedded

    after = client.get(f"/api/onboarding/tenants/{tid}/knowledge").json()
    assert "Rs. 650" in after[0]["content"]
    assert _critic_verdict(after, "A haircut is Rs. 500.") is False
    assert _critic_verdict(after, "A haircut is Rs. 650.") is True


def test_delete_knowledge_soft_deletes_and_price_no_longer_verified() -> None:
    db = _InMemoryOnboardingDB()
    client = _build_client(db)
    tid, cid = _tenant_with_rate_card(client, "del@glow.in")

    res = client.delete(f"/api/onboarding/tenants/{tid}/knowledge/{cid}")
    assert res.status_code == 204
    assert db.chunks[0].is_active is False  # soft delete, row kept

    listed = client.get(f"/api/onboarding/tenants/{tid}/knowledge").json()
    assert listed == []
    assert _critic_verdict(listed, "A haircut is Rs. 500.") is False

    again = client.delete(f"/api/onboarding/tenants/{tid}/knowledge/{cid}")
    assert again.status_code == 404


def test_replace_rate_card_deactivates_old_chunks() -> None:
    db = _InMemoryOnboardingDB()
    client = _build_client(db)
    tid, _ = _tenant_with_rate_card(client, "replace@glow.in")

    res = client.post(
        f"/api/onboarding/tenants/{tid}/knowledge/replace",
        json={"source_label": "Rate Card 2027", "content": "Haircut: Rs. 700\nSpa: Rs. 1200"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["chunks_deactivated"] == 1
    assert body["chunks_created"] >= 1

    listed = client.get(f"/api/onboarding/tenants/{tid}/knowledge").json()
    assert all("Rs. 500" not in c["content"] for c in listed)
    assert any("Rs. 700" in c["content"] for c in listed)
    assert _critic_verdict(listed, "A haircut is Rs. 500.") is False


def test_knowledge_edit_delete_are_tenant_scoped() -> None:
    db = _InMemoryOnboardingDB()
    client = _build_client(db)
    _, cid_a = _tenant_with_rate_card(client, "a@glow.in")
    tid_b, _ = _tenant_with_rate_card(client, "b@glow.in")

    patch = client.patch(
        f"/api/onboarding/tenants/{tid_b}/knowledge/{cid_a}",
        json={"content": "Haircut: Rs. 1"},
    )
    assert patch.status_code == 404
    delete = client.delete(f"/api/onboarding/tenants/{tid_b}/knowledge/{cid_a}")
    assert delete.status_code == 404
    assert all(c.is_active for c in db.chunks)


# ---- profile PATCH (business type, switches, location) ------------------------------


def _profile_client(geo: Any = None) -> tuple[TestClient, str, dict[str, int]]:
    from app.api.onboarding import get_geocode_fn

    calls = {"n": 0}

    async def _geo(address: str):
        calls["n"] += 1
        return geo

    db = _InMemoryOnboardingDB()
    client = _build_client(db)
    client.app.dependency_overrides[get_geocode_fn] = lambda: _geo
    res = client.post(
        "/api/onboarding/tenants",
        json={
            "business_name": "Shop",
            "business_category": "retail",
            "timezone": "Asia/Kolkata",
            "owner_name": "Owner",
            "owner_email": "o@shop.in",
            "owner_whatsapp_phone": "+919820012345",
        },
    )
    assert res.status_code == 201
    return client, res.json()["id"], calls


def test_profile_patch_custom_category_and_ecommerce_defaults() -> None:
    client, tid, _ = _profile_client()
    res = client.patch(
        f"/api/onboarding/tenants/{tid}/profile",
        json={"business_category": "Handmade candles", "business_type": "ecommerce"},
    )
    assert res.status_code == 200
    t = res.json()["tenant"]
    assert t["business_category"] == "Handmade candles"
    assert t["business_type"] == "ecommerce"
    assert t["booking_enabled"] is False
    assert t["products_enabled"] is True


def test_profile_patch_geocodes_address_and_explicit_pin_skips_it() -> None:
    client, tid, calls = _profile_client(geo=(12.9, 77.6))
    res = client.patch(f"/api/onboarding/tenants/{tid}/profile", json={"address": "MG Road"})
    assert res.json()["geocode_status"] == "ok"
    assert res.json()["tenant"]["latitude"] == 12.9
    assert calls["n"] == 1

    res = client.patch(
        f"/api/onboarding/tenants/{tid}/profile",
        json={"address": "Elsewhere", "latitude": 10.0, "longitude": 20.0},
    )
    assert res.json()["geocode_status"] == "pin"
    assert res.json()["tenant"]["longitude"] == 20.0
    assert calls["n"] == 1


def test_profile_patch_rejects_bad_pin_and_type() -> None:
    client, tid, _ = _profile_client()
    url = f"/api/onboarding/tenants/{tid}/profile"
    assert client.patch(url, json={"latitude": 123.0, "longitude": 10.0}).status_code == 422
    assert client.patch(url, json={"latitude": 10.0}).status_code == 422
    assert client.patch(url, json={"business_type": "nope"}).status_code == 422


def test_profile_patch_unsafe_website_url_is_400() -> None:
    client, tid, _ = _profile_client()
    res = client.patch(
        f"/api/onboarding/tenants/{tid}/profile", json={"website_url": "http://127.0.0.1/x"}
    )
    assert res.status_code == 400


def test_profile_patch_with_structured_address_formats_and_geocodes() -> None:
    client, tid, calls = _profile_client(geo=(12.9716, 77.5946))
    res = client.patch(
        f"/api/onboarding/tenants/{tid}/profile",
        json={
            "address_parts": {
                "building_or_unit": "Shop 4",
                "street": "MG Road",
                "landmark": "Near Metro",
                "city": "Bengaluru",
                "state": "Karnataka",
                "postal_code": "560001",
                "country": "India",
            }
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["geocode_status"] == "ok"
    assert body["tenant"]["address"] == (
        "Shop 4, MG Road, Near Metro, Bengaluru, Karnataka, 560001, India"
    )
    assert body["tenant"]["latitude"] == 12.9716
    assert body["tenant"]["longitude"] == 77.5946
    assert calls["n"] == 1


def test_geocode_preview_endpoint_found_and_not_found() -> None:
    client, tid, _ = _profile_client(geo=(18.5204, 73.8567))
    res = client.post(
        f"/api/onboarding/tenants/{tid}/geocode",
        json={
            "address_parts": {
                "street": "MG Road",
                "city": "Pune",
                "postal_code": "411001",
                "country": "India",
            }
        },
    )
    assert res.status_code == 200
    assert res.json() == {
        "found": True,
        "latitude": 18.5204,
        "longitude": 73.8567,
        "formatted_address": "MG Road, Pune, 411001, India",
    }

    client_nf, tid_nf, _ = _profile_client(geo=None)
    res_nf = client_nf.post(
        f"/api/onboarding/tenants/{tid_nf}/geocode",
        json={"address": "Nowhere Land"},
    )
    assert res_nf.status_code == 200
    assert res_nf.json() == {
        "found": False,
        "latitude": None,
        "longitude": None,
        "formatted_address": "Nowhere Land",
    }
