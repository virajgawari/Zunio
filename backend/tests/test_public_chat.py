"""Tests for Task 5.2: Public Customer Booking & Chat API (/api/public/{slug})."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient

from app.api.public_chat import (
    get_public_orchestrator_fn,
    get_public_rate_limiter,
    get_vision_extractor_fn,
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
    QueueToken,
    QueueTokenStatus,
    Tenant,
)
from app.core.orchestrator import OrchestratorResult
from app.core.rate_limit import SlidingWindowRateLimiter, _extract_message_tokens
from app.main import create_app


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


class _PublicChatDB:
    def __init__(self, tenants: list[Tenant], chunks: list[KnowledgeChunk] | None = None) -> None:
        self.tenants = list(tenants)
        self.chunks = list(chunks or [])
        self.leads: list[Lead] = []
        self.messages: list[Message] = []
        self.appointments: list[Appointment] = []
        self.queue_tokens: list[QueueToken] = []

    def add(self, obj: object) -> None:
        if isinstance(obj, Lead):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.leads.append(obj)
        elif isinstance(obj, Message):
            if obj.id is None:
                obj.id = uuid.uuid4()
            if obj.created_at is None:
                obj.created_at = datetime.now(UTC)
            self.messages.append(obj)
        elif isinstance(obj, Appointment):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.appointments.append(obj)
        elif isinstance(obj, QueueToken):
            if obj.id is None:
                obj.id = uuid.uuid4()
            if obj.created_at is None:
                obj.created_at = datetime.now(UTC)
            self.queue_tokens.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        params = stmt.compile().params

        if "FROM tenants" in sql:
            slug = next((v for k, v in params.items() if "public_slug" in k), None)
            if slug is not None:
                return _FakeResult([t for t in self.tenants if t.public_slug == slug])
            return _FakeResult(list(self.tenants))

        if "FROM leads" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            phone = next((v for k, v in params.items() if "customer_phone" in k), None)
            return _FakeResult(
                [
                    l
                    for l in self.leads
                    if (tid is None or l.tenant_id == tid)
                    and (phone is None or l.customer_phone == phone)
                ]
            )

        if "sum(" in sql.lower() and "FROM messages" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            return _FakeResult(
                [
                    sum(
                        _extract_message_tokens(m.token_usage)
                        for m in self.messages
                        if tid is None or m.tenant_id == tid
                    )
                ]
            )

        if "count(" in sql.lower() and "FROM messages" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            return _FakeResult(
                [
                    sum(
                        1
                        for m in self.messages
                        if (tid is None or m.tenant_id == tid)
                        and m.direction in (MessageDirection.OUTBOUND, MessageDirection.DRAFT)
                    )
                ]
            )

        if "FROM messages" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            lid = next((v for k, v in params.items() if "lead_id" in k), None)
            matched = [
                m
                for m in self.messages
                if (tid is None or m.tenant_id == tid)
                and (lid is None or m.lead_id == lid)
            ]
            if "DESC" in sql:
                matched = list(reversed(matched))
            return _FakeResult(matched)

        if "FROM knowledge_chunks" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            return _FakeResult([c for c in self.chunks if tid is None or c.tenant_id == tid])

        if "FROM appointments" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            lid = next((v for k, v in params.items() if "lead_id" in k), None)
            return _FakeResult(
                [
                    a
                    for a in self.appointments
                    if (tid is None or a.tenant_id == tid)
                    and (lid is None or a.lead_id == lid)
                ]
            )

        if "FROM queue_tokens" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            lid = next((v for k, v in params.items() if "lead_id" in k), None)
            if "count(" in sql.lower():
                return _FakeResult(
                    [
                        sum(
                            1
                            for q in self.queue_tokens
                            if (tid is None or q.tenant_id == tid)
                            and q.status == QueueTokenStatus.WAITING.value
                            and q.token_number is not None
                            and q.token_number < min(
                                (qt.token_number for qt in self.queue_tokens if qt.lead_id == lid and qt.token_number),
                                default=0,
                            )
                        )
                    ]
                )
            matched = [
                q
                for q in self.queue_tokens
                if (tid is None or q.tenant_id == tid)
                and (lid is None or q.lead_id == lid)
            ]
            if "DESC" in sql:
                matched = list(reversed(matched))
            return _FakeResult(matched)

        return _FakeResult([])


def _make_tenant(name: str, slug: str) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name=name,
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Ananya",
        owner_email=f"{slug}@private-owner.in",
        owner_whatsapp_phone="+919820012345",
        owner_password_hash="pbkdf2_sha256$600000$secret$hash",
        whatsapp_access_token="encrypted-secret-token",
        public_slug=slug,
        working_hours={"mon": ["10:00", "19:00"]},
        automation_mode=AutomationMode.AUTOPILOT,
        plan_status=PlanStatus.TRIAL,
        monthly_token_cap=500000,
    )


def test_public_profile_exposes_only_safe_fields() -> None:
    tenant = _make_tenant("SmileCare Dental", "smilecare-dental")
    db = _PublicChatDB([tenant])
    app = create_app()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    assert client.get("/api/public/nonexistent-clinic").status_code == 404

    res = client.get("/api/public/smilecare-dental")
    assert res.status_code == 200
    body = res.json()
    assert body["slug"] == "smilecare-dental"
    assert body["business_name"] == "SmileCare Dental"
    assert body["timezone"] == "Asia/Kolkata"
    assert "SmileCare Dental" in body["welcome_message"]

    # Sensitive fields must NEVER leak on public endpoint
    for secret_key in (
        "owner_email",
        "owner_whatsapp_phone",
        "owner_password_hash",
        "whatsapp_access_token",
        "billing_customer_id",
    ):
        assert secret_key not in body


def test_public_chat_requires_matching_visitor_token_and_returns_citations() -> None:
    t1 = _make_tenant("SmileCare Dental", "smilecare-dental")
    t2 = _make_tenant("Glow Salon", "glow-salon")
    chunk_id = uuid.uuid4()
    chunk = KnowledgeChunk(
        id=chunk_id,
        tenant_id=t1.id,
        source_type="manual",
        source_label="Dental Rate Card 2026",
        content="Teeth Scaling & Polishing: Rs. 1,500 (30 mins). Consultation: Rs. 500.",
        embedding=[0.0] * 768,
        is_active=True,
    )
    db = _PublicChatDB([t1, t2], chunks=[chunk])
    limiter = SlidingWindowRateLimiter()
    settings = Settings(
        secret_key="public-chat-test-secret",
        rate_limit_ip_per_minute=20,
        rate_limit_tenant_per_minute=200,
    )

    async def _fake_orch(session, *, tenant, lead, message_text, recent_history=None, **_kwargs):
        reply = "Teeth Scaling & Polishing is Rs. 1,500 (30 mins)."
        session.add(
            Message(
                id=uuid.uuid4(),
                tenant_id=tenant.id,
                lead_id=lead.id,
                direction=MessageDirection.OUTBOUND,
                content=reply,
                cited_chunk_ids=[chunk_id],
                critic_verdict="approved",
            )
        )
        lead.state = LeadState.QUALIFYING
        lead.interested_service = "Teeth Scaling"
        return OrchestratorResult(
            status="replied",
            reply_text=reply,
            lead_state=LeadState.QUALIFYING,
            source_agent="rag",
            critic_verdict="approved",
        )

    app = create_app()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_public_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_public_orchestrator_fn] = lambda: _fake_orch
    client = TestClient(app)

    # Missing visitor token -> 401
    assert (
        client.post("/api/public/smilecare-dental/messages", json={"message": "Scaling price?"}).status_code
        == 401
    )

    # Issue visitor session for t2 ("glow-salon") and try using it on t1 ("smilecare-dental") -> 403
    s2 = client.post("/api/public/glow-salon/session").json()
    cross_res = client.post(
        "/api/public/smilecare-dental/messages",
        json={"message": "Scaling price?"},
        headers={"X-Visitor-Token": s2["visitor_token"]},
    )
    assert cross_res.status_code == 403

    # Valid session for t1 -> 200 with verified cited_sources
    s1 = client.post("/api/public/smilecare-dental/session").json()
    headers = {"X-Visitor-Token": s1["visitor_token"]}
    send_res = client.post(
        "/api/public/smilecare-dental/messages",
        json={"message": "What is the price for scaling?", "customer_name": "Priya"},
        headers=headers,
    )
    assert send_res.status_code == 200
    body = send_res.json()
    assert body["reply_text"] == "Teeth Scaling & Polishing is Rs. 1,500 (30 mins)."
    assert body["lead_state"] == "QUALIFYING"
    assert len(body["cited_sources"]) == 1
    assert body["cited_sources"][0]["source_label"] == "Dental Rate Card 2026"

    # History returns the exact same thread scoped to this visitor
    hist_res = client.get("/api/public/smilecare-dental/history", headers=headers)
    assert hist_res.status_code == 200
    hist = hist_res.json()
    assert hist["visitor_id"] == s1["visitor_id"]
    assert len(hist["messages"]) == 2


# --------------------------------------------------------------------------- Task 7.2


def _contact_client(orch, monkeypatch, *, resend_key: str = "re_test"):
    import app.api.public_chat as public_chat_module

    tenant = _make_tenant("Glow Salon", "glow-salon")
    db = _PublicChatDB([tenant])
    settings = Settings(
        secret_key="public-chat-test-secret",
        rate_limit_ip_per_minute=50,
        rate_limit_tenant_per_minute=200,
        resend_api_key=resend_key,
    )
    sent: list[Any] = []

    async def _fake_send(email, *, settings):
        sent.append(email)
        return True

    monkeypatch.setattr(public_chat_module, "send_owner_email", _fake_send)

    app = create_app()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_public_rate_limiter] = lambda: SlidingWindowRateLimiter()
    app.dependency_overrides[get_public_orchestrator_fn] = lambda: orch
    client = TestClient(app)
    session = client.post("/api/public/glow-salon/session").json()
    headers = {"X-Visitor-Token": session["visitor_token"]}
    return client, headers, db, tenant, sent


async def _reply_orch(session, *, tenant, lead, message_text, recent_history=None, **_kwargs):
    return OrchestratorResult(
        status="replied",
        reply_text="Sure!",
        lead_state=LeadState.QUALIFYING,
        critic_verdict="approved",
    )


def test_public_chat_rejects_invalid_mobile(monkeypatch) -> None:
    client, headers, db, _t, sent = _contact_client(_reply_orch, monkeypatch)
    res = client.post(
        "/api/public/glow-salon/messages",
        json={"message": "Book me", "customer_name": "Asha", "customer_phone": "12345"},
        headers=headers,
    )
    assert res.status_code == 422
    assert res.json()["detail"] == "Enter a valid mobile number."
    assert db.leads == []
    assert sent == []


def test_public_chat_saves_normalised_contact_phone(monkeypatch) -> None:
    client, headers, db, _t, sent = _contact_client(_reply_orch, monkeypatch)
    res = client.post(
        "/api/public/glow-salon/messages",
        json={"message": "Book me", "customer_name": "Asha", "customer_phone": "98200 12345"},
        headers=headers,
    )
    assert res.status_code == 200
    body = res.json()
    assert body["contact_phone"] == "+919820012345"
    assert body["customer_name"] == "Asha"
    assert body["owner_notified"] is False
    assert db.leads[0].contact_phone == "+919820012345"
    assert db.leads[0].customer_phone != "+919820012345"
    assert sent == []

    hist = client.get("/api/public/glow-salon/history", headers=headers).json()
    assert hist["contact_phone"] == "+919820012345"


def test_public_chat_booking_queues_owner_email(monkeypatch) -> None:
    async def _book_orch(session, *, tenant, lead, message_text, recent_history=None, **_kwargs):
        appt = Appointment(
            id=uuid.uuid4(),
            tenant_id=tenant.id,
            lead_id=lead.id,
            service_name="Haircut",
            quoted_price=None,
            currency="INR",
            start_time=datetime(2026, 12, 10, 4, 30, tzinfo=UTC),
            end_time=datetime(2026, 12, 10, 5, 0, tzinfo=UTC),
            status=AppointmentStatus.CONFIRMED,
        )
        session.add(appt)
        lead.state = LeadState.BOOKED
        return OrchestratorResult(
            status="replied",
            reply_text="Booked!",
            lead_state=LeadState.BOOKED,
            critic_verdict="approved",
            appointment=appt,
        )

    client, headers, _db, tenant, sent = _contact_client(_book_orch, monkeypatch)
    res = client.post(
        "/api/public/glow-salon/messages",
        json={"message": "10 AM", "customer_name": "Asha", "customer_phone": "9820012345"},
        headers=headers,
    )
    assert res.status_code == 200
    assert len(sent) == 1
    assert sent[0].to == tenant.owner_email
    assert "New booking: Haircut" in sent[0].subject
    assert "+919820012345" in sent[0].body


def test_public_chat_escalation_queues_email_and_sets_owner_notified(monkeypatch) -> None:
    async def _esc_orch(session, *, tenant, lead, message_text, recent_history=None, **kwargs):
        lead.state = LeadState.ESCALATED
        await kwargs["escalation_hook"](tenant, lead, "Customer asked for a human")
        return OrchestratorResult(
            status="escalated",
            reply_text="Our team will contact you shortly.",
            lead_state=LeadState.ESCALATED,
            critic_verdict="skipped",
        )

    client, headers, _db, _t, sent = _contact_client(_esc_orch, monkeypatch)
    res = client.post(
        "/api/public/glow-salon/messages",
        json={"message": "Talk to a human", "customer_name": "Asha", "customer_phone": "9820012345"},
        headers=headers,
    )
    assert res.status_code == 200
    assert res.json()["owner_notified"] is True
    assert len(sent) == 1
    assert "escalated" in sent[0].subject
    assert "wa.me" not in sent[0].body


def test_public_chat_no_email_when_resend_unconfigured(monkeypatch) -> None:
    async def _esc_orch(session, *, tenant, lead, message_text, recent_history=None, **kwargs):
        lead.state = LeadState.ESCALATED
        await kwargs["escalation_hook"](tenant, lead, "Customer asked for a human")
        return OrchestratorResult(
            status="escalated",
            reply_text="Our team will contact you shortly.",
            lead_state=LeadState.ESCALATED,
            critic_verdict="skipped",
        )

    client, headers, _db, _t, sent = _contact_client(_esc_orch, monkeypatch, resend_key="")
    res = client.post(
        "/api/public/glow-salon/messages",
        json={"message": "Talk to a human"},
        headers=headers,
    )
    assert res.status_code == 200
    assert res.json()["owner_notified"] is False
    assert sent == []


def _public_body(tenant: Tenant) -> dict:
    app = create_app()
    db = _PublicChatDB([tenant])

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    return TestClient(app).get(f"/api/public/{tenant.public_slug}").json()


def test_public_profile_location_only_when_allowed() -> None:
    t = _make_tenant("Shop", "shop")
    t.address, t.latitude, t.longitude = "MG Road", 12.9, 77.6
    t.location_enabled = True
    body = _public_body(t)
    assert body["location"] == {"latitude": 12.9, "longitude": 77.6, "address": "MG Road"}

    t.location_enabled = False
    assert _public_body(t)["location"] is None

    t.location_enabled = True
    t.latitude = t.longitude = None
    assert _public_body(t)["location"] is None


def test_public_chat_image_upload_extracts_context_and_rejects_bad_mime(monkeypatch) -> None:
    captured: list[str] = []

    async def _img_orch(session, *, tenant, lead, message_text, recent_history=None, **_kwargs):
        captured.append(message_text)
        reply = "I see you shared a prescription for dental cleaning."
        session.add(
            Message(
                id=uuid.uuid4(),
                tenant_id=tenant.id,
                lead_id=lead.id,
                direction=MessageDirection.OUTBOUND,
                content=reply,
                critic_verdict="approved",
            )
        )
        lead.state = LeadState.QUALIFYING
        return OrchestratorResult(
            status="replied",
            reply_text=reply,
            lead_state=LeadState.QUALIFYING,
            source_agent="2_rag",
            critic_verdict="approved",
        )

    async def _fake_vision(raw_bytes: bytes, mime_type: str, caption: str) -> tuple[str, str]:
        assert len(raw_bytes) > 0
        assert mime_type == "image/png"
        return "- Dental prescription: Teeth Scaling", "gemini"

    client, headers, _db, _t, _sent = _contact_client(_img_orch, monkeypatch)
    client.app.dependency_overrides[get_vision_extractor_fn] = lambda: _fake_vision

    bad_res = client.post(
        "/api/public/glow-salon/messages/image",
        files={"image": ("bad.txt", b"hello", "text/plain")},
        data={"message": "check this"},
        headers=headers,
    )
    assert bad_res.status_code == 422

    ok_res = client.post(
        "/api/public/glow-salon/messages/image",
        files={"image": ("rx.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
        data={"message": "What is the price for this?"},
        headers=headers,
    )
    assert ok_res.status_code == 200
    assert len(captured) == 1
    assert "What is the price for this?" in captured[0]
    assert "Dental prescription: Teeth Scaling" in captured[0]


def test_public_book_token_creates_appointment_and_live_token(monkeypatch) -> None:
    async def _noop_orch(session, *, tenant, lead, message_text, recent_history=None, **_kwargs):
        return OrchestratorResult(
            status="replied",
            reply_text="ok",
            lead_state=lead.state,
            critic_verdict="approved",
        )

    client, headers, db, _t, _sent = _contact_client(_noop_orch, monkeypatch)
    res = client.post(
        "/api/public/glow-salon/book-token",
        json={
            "slot_start_iso": "2026-12-08T10:30:00+05:30",
            "slot_end_iso": "2026-12-08T11:00:00+05:30",
            "customer_name": "Rohan",
            "customer_phone": "9820012345",
            "reason": "Toothache checkup",
            "service_name": "Dental Consultation",
        },
        headers=headers,
    )
    assert res.status_code == 200
    body = res.json()
    assert body["lead_state"] == "BOOKED"
    assert body["appointment"] is not None
    assert body["appointment"]["service_name"] == "Dental Consultation"
    assert body["queue_token"] is not None
    assert body["queue_token"]["status"] == "pending_approval"
    assert body["queue_token"]["token_number"] is None
    assert "Toothache checkup" in (body["queue_token"]["notes"] or "")

    # Simulate receptionist approving token on /desk
    db.queue_tokens[0].status = QueueTokenStatus.WAITING.value
    db.queue_tokens[0].token_number = 7

    hist = client.get("/api/public/glow-salon/history", headers=headers)
    assert hist.status_code == 200
    h_body = hist.json()
    assert h_body["queue_token"]["status"] == "waiting"
    assert h_body["queue_token"]["token_number"] == 7
    assert h_body["queue_token"]["people_ahead"] == 0
