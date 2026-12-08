"""Tests for OAuth 2.1 + PKCE Website Connect, Dashboard Websites, and External Booking API."""

from __future__ import annotations

import base64
import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from app.core.auth import create_access_token
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import (
    Appointment,
    AutomationMode,
    Lead,
    OAuthAuthCode,
    PlanStatus,
    QueueToken,
    Tenant,
    WebsiteConnection,
)
from app.main import create_app


class _FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalar_one_or_none(self) -> Any:
        return self._items[0] if self._items else None

    def scalars(self) -> _FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._items)

    def first(self) -> Any:
        return self._items[0] if self._items else None


class _ConnectDB:
    def __init__(self, tenants: list[Tenant]) -> None:
        self.tenants = list(tenants)
        self.connections: list[WebsiteConnection] = []
        self.auth_codes: list[OAuthAuthCode] = []
        self.appointments: list[Appointment] = []
        self.leads: list[Lead] = []
        self.queue_tokens: list[QueueToken] = []

    def add(self, obj: object) -> None:
        now = datetime.now(UTC)
        if isinstance(obj, WebsiteConnection):
            if not obj.id:
                obj.id = uuid.uuid4()
            if not getattr(obj, "created_at", None):
                obj.created_at = now
            if not getattr(obj, "updated_at", None):
                obj.updated_at = now
            self.connections.append(obj)
        elif isinstance(obj, OAuthAuthCode):
            if not getattr(obj, "created_at", None):
                obj.created_at = now
            self.auth_codes.append(obj)
        elif isinstance(obj, Appointment):
            if not obj.id:
                obj.id = uuid.uuid4()
            if not getattr(obj, "created_at", None):
                obj.created_at = now
            self.appointments.append(obj)
        elif isinstance(obj, Lead):
            if not obj.id:
                obj.id = uuid.uuid4()
            self.leads.append(obj)
        elif isinstance(obj, QueueToken):
            if not obj.id:
                obj.id = uuid.uuid4()
            if not getattr(obj, "created_at", None):
                obj.created_at = now
            self.queue_tokens.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def refresh(self, _obj: object) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        params = stmt.compile().params

        if "FROM tenants" in sql:
            tid = next((v for k, v in params.items() if k.startswith("id")), None)
            slug = next((v for k, v in params.items() if "public_slug" in k), None)
            return _FakeResult(
                [
                    t
                    for t in self.tenants
                    if (tid is None or t.id == tid)
                    and (slug is None or t.public_slug == slug)
                ]
            )

        if "FROM oauth_auth_codes" in sql:
            ch = next((v for k, v in params.items() if "code_hash" in k), None)
            return _FakeResult(
                [c for c in self.auth_codes if ch is None or c.code_hash == ch]
            )

        if "FROM website_connections" in sql:
            cid = next((v for k, v in params.items() if k.startswith("id")), None)
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            pkh = next(
                (v for k, v in params.items() if "publishable_key_hash" in k), None
            )
            orig = next((v for k, v in params.items() if "origin" in k), None)
            active_only = "is_active IS true" in sql or "is_active = true" in sql
            revoked_null = "revoked_at IS NULL" in sql
            rows = [
                c
                for c in self.connections
                if (cid is None or c.id == cid)
                and (tid is None or c.tenant_id == tid)
                and (pkh is None or c.publishable_key_hash == pkh)
                and (orig is None or c.origin == orig)
                and (not active_only or c.is_active)
                and (not revoked_null or c.revoked_at is None)
            ]
            return _FakeResult(rows)

        if "FROM appointments" in sql:
            if "JOIN leads" in sql:
                return _FakeResult([])
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            return _FakeResult(
                [a for a in self.appointments if tid is None or a.tenant_id == tid]
            )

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

        if "FROM queue_tokens" in sql:
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            qdate = next((v for k, v in params.items() if "queue_date" in k), None)
            skey = next((v for k, v in params.items() if "session_key" in k), None)
            phone = next((v for k, v in params.items() if "customer_phone" in k), None)
            rows = [
                q
                for q in self.queue_tokens
                if (tid is None or q.tenant_id == tid)
                and (qdate is None or q.queue_date == qdate)
                and (skey is None or q.session_key == skey)
                and (phone is None or q.customer_phone == phone)
            ]
            return _FakeResult(rows)

        return _FakeResult([])


def _make_tenant(
    *,
    slug: str = "smile-clinic",
    booking_mode: str = "time_slots",
    suspended: bool = False,
) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name="Smile Clinic",
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Rao",
        owner_email=f"{slug}@example.com",
        owner_whatsapp_phone="+919876543210",
        public_slug=slug,
        working_hours={
            "mon": ["09:00", "20:00"],
            "tue": ["09:00", "20:00"],
            "wed": ["09:00", "20:00"],
            "thu": ["09:00", "20:00"],
            "fri": ["09:00", "20:00"],
            "sat": ["09:00", "20:00"],
            "sun": ["09:00", "20:00"],
        },
        service_catalog=[{"service_keyword": "Cleaning", "duration_minutes": 30}],
        capacity=1,
        automation_mode=AutomationMode.AUTOPILOT,
        plan_status=PlanStatus.ACTIVE,
        booking_enabled=True,
        booking_mode=booking_mode,
        require_booking_approval=False,
        queue_sessions=[
            {"key": "morning", "label": "Morning OPD", "start": "09:00", "end": "13:00", "max_tokens": 40}
        ],
        avg_token_minutes=10,
        is_suspended=suspended,
    )


def _pkce_pair() -> tuple[str, str]:
    verifier = "a" * 50
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _build_client(db: _ConnectDB) -> tuple[TestClient, Settings]:
    settings = Settings(
        app_env="test",
        auth_required=True,
        secret_key="test-secret-key-at-least-32-chars-long",
        web_base_url="https://zeroleak.example.com",
    )
    app = create_app(settings_override=settings)

    async def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app), settings


def test_oauth_pkce_connect_flow_and_errors() -> None:
    tenant = _make_tenant()
    db = _ConnectDB([tenant])
    client, settings = _build_client(db)
    token = create_access_token(
        tenant_id=tenant.id, email=tenant.owner_email, settings=settings
    )
    verifier, challenge = _pkce_pair()

    # 1. Authorize without auth -> 401
    unauth = client.post(
        "/api/oauth/authorize",
        json={
            "redirect_uri": "https://smileclinic.com/callback",
            "code_challenge": challenge,
        },
    )
    assert unauth.status_code == 401

    # 2. Authorize with owner session -> code + redirect_to
    auth_res = client.post(
        "/api/oauth/authorize",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "redirect_uri": "https://smileclinic.com/callback",
            "code_challenge": challenge,
            "site_name": "Smile Main Site",
            "state": "xyz123",
        },
    )
    assert auth_res.status_code == 200
    auth_data = auth_res.json()
    assert auth_data["origin"] == "https://smileclinic.com"
    assert "code=" in auth_data["redirect_to"]
    assert "state=xyz123" in auth_data["redirect_to"]
    code = auth_data["code"]

    # 3. Wrong code_verifier -> 400
    bad_exchange = client.post(
        "/api/oauth/token",
        json={
            "code": code,
            "code_verifier": "b" * 50,
            "redirect_uri": "https://smileclinic.com/callback",
        },
    )
    assert bad_exchange.status_code == 400

    # 4. Valid exchange -> returns zl_pk_ key & ZeroLeak URLs
    ok_exchange = client.post(
        "/api/oauth/token",
        json={
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": "https://smileclinic.com/callback",
        },
    )
    assert ok_exchange.status_code == 200
    ex_data = ok_exchange.json()
    assert ex_data["publishable_key"].startswith("zl_pk_")
    assert ex_data["origin"] == "https://smileclinic.com"
    assert ex_data["business"]["public_slug"] == "smile-clinic"
    assert ex_data["business"]["hosted_chat_url"] == "https://zeroleak.example.com/b/smile-clinic"

    # 5. Reusing code -> 400
    reuse = client.post(
        "/api/oauth/token",
        json={
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": "https://smileclinic.com/callback",
        },
    )
    assert reuse.status_code == 400


def test_dashboard_websites_crud_and_idor_blocked() -> None:
    t1 = _make_tenant(slug="clinic-one")
    t2 = _make_tenant(slug="clinic-two")
    db = _ConnectDB([t1, t2])
    client, settings = _build_client(db)
    tok1 = create_access_token(tenant_id=t1.id, email=t1.owner_email, settings=settings)

    # Create website connection for t1
    create_res = client.post(
        f"/api/dashboard/{t1.id}/websites",
        headers={"Authorization": f"Bearer {tok1}"},
        json={"site_name": "Clinic One Web", "origin": "https://clinicone.in/home"},
    )
    assert create_res.status_code == 201
    created = create_res.json()
    assert created["publishable_key"].startswith("zl_pk_")
    assert created["connection"]["origin"] == "https://clinicone.in"
    conn_id = created["connection"]["id"]

    # Cross-tenant list blocked (403)
    idor_res = client.get(
        f"/api/dashboard/{t2.id}/websites",
        headers={"Authorization": f"Bearer {tok1}"},
    )
    assert idor_res.status_code == 403

    # List t1 websites
    list_res = client.get(
        f"/api/dashboard/{t1.id}/websites",
        headers={"Authorization": f"Bearer {tok1}"},
    )
    assert list_res.status_code == 200
    assert len(list_res.json()["connections"]) == 1

    # Revoke
    rev_res = client.delete(
        f"/api/dashboard/{t1.id}/websites/{conn_id}",
        headers={"Authorization": f"Bearer {tok1}"},
    )
    assert rev_res.status_code == 200
    assert rev_res.json()["is_active"] is False


def test_external_booking_slots_and_appointment_with_origin_enforcement() -> None:
    tenant = _make_tenant(slug="dental-hub", booking_mode="time_slots")
    db = _ConnectDB([tenant])
    client, settings = _build_client(db)
    tok = create_access_token(tenant_id=tenant.id, email=tenant.owner_email, settings=settings)

    create_res = client.post(
        f"/api/dashboard/{tenant.id}/websites",
        headers={"Authorization": f"Bearer {tok}"},
        json={"site_name": "Dental Hub", "origin": "https://dentalhub.com"},
    )
    pub_key = create_res.json()["publishable_key"]
    conn_id = uuid.UUID(create_res.json()["connection"]["id"])

    # Wrong Origin -> 403
    wrong_origin = client.get(
        "/api/v1/booking/config",
        headers={"X-ZeroLeak-Key": pub_key, "Origin": "https://evil.com"},
    )
    assert wrong_origin.status_code == 403

    # Matching Origin -> 200
    cfg_res = client.get(
        "/api/v1/booking/config",
        headers={"X-ZeroLeak-Key": pub_key, "Origin": "https://dentalhub.com"},
    )
    assert cfg_res.status_code == 200
    cfg = cfg_res.json()
    assert cfg["booking_mode"] == "time_slots"
    assert "return_url=https%3A%2F%2Fdentalhub.com" in cfg["more_info_url"]

    # Create appointment on website
    ist = ZoneInfo("Asia/Kolkata")
    future_slot = (datetime.now(ist) + timedelta(days=1)).replace(
        hour=11, minute=0, second=0, microsecond=0
    )
    book_res = client.post(
        "/api/v1/booking/appointments",
        headers={"X-ZeroLeak-Key": pub_key, "Origin": "https://dentalhub.com"},
        json={
            "customer_name": "Asha Mehta",
            "customer_phone": "9876543210",
            "start_iso": future_slot.isoformat(),
            "service_name": "Cleaning",
        },
    )
    assert book_res.status_code == 201
    book_data = book_res.json()
    assert book_data["status"] == "confirmed"
    assert "https://zeroleak.example.com/b/dental-hub" in book_data["more_info_url"]
    assert len(db.appointments) == 1
    assert db.appointments[0].website_connection_id == conn_id

    # Validate return_url endpoint
    ok_ret = client.get(
        "/api/public/dental-hub/validate-return?url=https://dentalhub.com/thanks"
    )
    assert ok_ret.status_code == 200
    assert ok_ret.json()["allowed"] is True

    bad_ret = client.get(
        "/api/public/dental-hub/validate-return?url=https://phish.example.org"
    )
    assert bad_ret.status_code == 200
    assert bad_ret.json()["allowed"] is False

    # Revoke key -> subsequent call returns 401
    client.delete(
        f"/api/dashboard/{tenant.id}/websites/{conn_id}",
        headers={"Authorization": f"Bearer {tok}"},
    )
    revoked_call = client.get(
        "/api/v1/booking/config",
        headers={"X-ZeroLeak-Key": pub_key, "Origin": "https://dentalhub.com"},
    )
    assert revoked_call.status_code == 401


def test_external_booking_token_queue_and_suspended_tenant() -> None:
    tenant = _make_tenant(slug="opd-care", booking_mode="token_queue")
    db = _ConnectDB([tenant])
    client, settings = _build_client(db)
    tok = create_access_token(tenant_id=tenant.id, email=tenant.owner_email, settings=settings)

    pub_key = client.post(
        f"/api/dashboard/{tenant.id}/websites",
        headers={"Authorization": f"Bearer {tok}"},
        json={"site_name": "OPD Care", "origin": "https://opdcare.in"},
    ).json()["publishable_key"]

    # Request token from external website
    tok_res = client.post(
        "/api/v1/booking/tokens",
        headers={"X-ZeroLeak-Key": pub_key, "Origin": "https://opdcare.in"},
        json={"customer_name": "Rahul", "customer_phone": "9123456789"},
    )
    assert tok_res.status_code == 201
    tok_data = tok_res.json()
    assert tok_data["status"] == "pending_approval"
    assert tok_data["token_number"] is None
    assert "https://zeroleak.example.com/q/opd-care" in tok_data["more_info_url"]
    assert "return_url=https%3A%2F%2Fopdcare.in" in tok_data["more_info_url"]
    assert len(db.queue_tokens) == 1
    assert db.queue_tokens[0].website_connection_id is not None

    # Suspended tenant -> 403
    tenant.is_suspended = True
    susp_res = client.get(
        "/api/v1/booking/config",
        headers={"X-ZeroLeak-Key": pub_key, "Origin": "https://opdcare.in"},
    )
    assert susp_res.status_code == 403
