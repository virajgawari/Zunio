"""Tests for Task 5.1: Auth, Tenant RBAC, Public Slug & Visitor Session Tokens."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.auth import (
    SESSION_COOKIE_NAME,
    create_access_token,
    create_visitor_token,
    decode_access_token,
    decode_visitor_token,
    generate_slug,
    hash_password,
    verify_password,
)
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import (
    Appointment,
    AutomationMode,
    KnowledgeChunk,
    Lead,
    Message,
    PlanStatus,
    Tenant,
)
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


class _AuthTestDB:
    """In-memory AsyncSession stand-in supporting auth, slug, dashboard & admin queries."""

    def __init__(self) -> None:
        self.tenants: list[Tenant] = []
        self.leads: list[Lead] = []
        self.messages: list[Message] = []
        self.chunks: list[KnowledgeChunk] = []
        self.appointments: list[Appointment] = []

    def add(self, obj: object) -> None:
        if isinstance(obj, Tenant):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.tenants.append(obj)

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
            if any("owner_email" in k for k in params):
                email = next(v for k, v in params.items() if "owner_email" in k)
                return _FakeResult([t for t in self.tenants if t.owner_email == email])
            if any("public_slug" in k for k in params):
                slug = next(v for k, v in params.items() if "public_slug" in k)
                return _FakeResult([t for t in self.tenants if t.public_slug == slug])
            if any(k.startswith("id") for k in params):
                tid = next(v for k, v in params.items() if k.startswith("id"))
                return _FakeResult([t for t in self.tenants if t.id == tid])
            return _FakeResult(list(self.tenants))

        if "count(" in sql.lower():
            return _FakeResult([0])

        return _FakeResult([])


def _build_client(
    db: _AuthTestDB,
    *,
    auth_required: bool = True,
    founder_email: str = "founder@zeroleak.ai",
    founder_secret: str = "super-admin-secret",
    invite_code: str = "",
) -> TestClient:
    settings = Settings(
        app_env="production" if auth_required else "development",
        auth_required=auth_required,
        secret_key="test-jwt-signing-secret-32-bytes-long",
        founder_admin_email=founder_email,
        founder_admin_secret=founder_secret,
        invite_code=invite_code,
    )
    app = create_app()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


# ---------------------------------------------------------------------------
# Unit Tests: Password Hashing, Slugs & JWTs
# ---------------------------------------------------------------------------


def test_password_hash_and_verify() -> None:
    hashed = hash_password("ClinicPass123!")
    assert hashed.startswith("pbkdf2_sha256$")
    assert verify_password("ClinicPass123!", hashed) is True
    assert verify_password("WrongPass123!", hashed) is False
    assert verify_password("ClinicPass123!", None) is False

    with pytest.raises(ValueError, match="at least 8 characters"):
        hash_password("short")


def test_slug_generation() -> None:
    assert generate_slug("SmileCare Dental & Implant Clinic!") == "smilecare-dental-implant-clinic"
    assert generate_slug("  Glow Salon   ") == "glow-salon"
    assert generate_slug("@@@").startswith("business-")


def test_jwt_and_visitor_token_roundtrip_and_isolation() -> None:
    settings = Settings(secret_key="unit-test-secret-key")
    tid = uuid.uuid4()

    vendor_jwt = create_access_token(tenant_id=tid, email="dr@clinic.in", role="vendor", settings=settings)
    claims = decode_access_token(vendor_jwt, settings)
    assert claims.tenant_id == tid
    assert claims.email == "dr@clinic.in"
    assert claims.role == "vendor"

    # Visitor token cannot be decoded as vendor token and vice versa
    visitor_jwt = create_visitor_token(
        tenant_id=tid, visitor_id="web_abc123", slug="smilecare", settings=settings
    )
    v_claims = decode_visitor_token(visitor_jwt, settings)
    assert v_claims.tenant_id == tid
    assert v_claims.visitor_id == "web_abc123"
    assert v_claims.slug == "smilecare"

    with pytest.raises(ValueError, match="not a vendor access token"):
        decode_access_token(visitor_jwt, settings)
    with pytest.raises(ValueError, match="not a visitor session token"):
        decode_visitor_token(vendor_jwt, settings)


# ---------------------------------------------------------------------------
# API Integration Tests: Register, Login, /me, RBAC IDOR & Admin
# ---------------------------------------------------------------------------


def test_register_login_me_and_slug_deduplication() -> None:
    db = _AuthTestDB()
    client = _build_client(db, auth_required=True)

    # Register first clinic
    r1 = client.post(
        "/api/auth/register",
        json={
            "business_name": "SmileCare Dental",
            "owner_name": "Dr. Ananya",
            "owner_email": "ananya@smilecare.in",
            "owner_whatsapp_phone": "+919820012345",
            "password": "StrongPassword123!",
        },
    )
    assert r1.status_code == 201
    body1 = r1.json()
    assert body1["token_type"] == "bearer"
    assert body1["tenant"]["public_slug"] == "smilecare-dental"
    assert body1["tenant"]["role"] == "vendor"
    assert SESSION_COOKIE_NAME in r1.cookies
    token1 = body1["access_token"]
    tid1 = body1["tenant"]["id"]

    # Register second clinic with same business name -> gets suffixed unique slug
    r2 = client.post(
        "/api/auth/register",
        json={
            "business_name": "SmileCare Dental",
            "owner_name": "Dr. Vikram",
            "owner_email": "vikram@smilecare2.in",
            "owner_whatsapp_phone": "+919820099999",
            "password": "AnotherPassword123!",
        },
    )
    assert r2.status_code == 201
    assert r2.json()["tenant"]["public_slug"] == "smilecare-dental-2"

    # Duplicate email returns 409
    dup = client.post(
        "/api/auth/register",
        json={
            "business_name": "Dup Clinic",
            "owner_name": "Dr. Dup",
            "owner_email": "ananya@smilecare.in",
            "owner_whatsapp_phone": "+919820012345",
            "password": "StrongPassword123!",
        },
    )
    assert dup.status_code == 409

    # /api/auth/me works with Bearer token and rejects unauthenticated requests
    client.cookies.clear()
    assert client.get("/api/auth/me").status_code == 401
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token1}"})
    assert me.status_code == 200
    assert me.json()["id"] == tid1

    # Login with wrong password -> 401, right password -> 200
    bad_login = client.post(
        "/api/auth/login",
        json={"email": "ananya@smilecare.in", "password": "WrongPassword!"},
    )
    assert bad_login.status_code == 401

    good_login = client.post(
        "/api/auth/login",
        json={"email": "ananya@smilecare.in", "password": "StrongPassword123!"},
    )
    assert good_login.status_code == 200
    assert good_login.json()["tenant"]["id"] == tid1


def test_cross_tenant_idor_blocked_with_403() -> None:
    db = _AuthTestDB()
    client = _build_client(db, auth_required=True)

    r_a = client.post(
        "/api/auth/register",
        json={
            "business_name": "Clinic Alpha",
            "owner_name": "Dr. Alpha",
            "owner_email": "alpha@clinic.in",
            "owner_whatsapp_phone": "+919820000001",
            "password": "PasswordAlpha123!",
        },
    )
    r_b = client.post(
        "/api/auth/register",
        json={
            "business_name": "Clinic Beta",
            "owner_name": "Dr. Beta",
            "owner_email": "beta@clinic.in",
            "owner_whatsapp_phone": "+919820000002",
            "password": "PasswordBeta123!",
        },
    )
    token_a = r_a.json()["access_token"]
    tid_a = r_a.json()["tenant"]["id"]
    tid_b = r_b.json()["tenant"]["id"]
    client.cookies.clear()

    # Unauthenticated request to tenant dashboard -> 401
    assert client.get(f"/api/dashboard/{tid_a}/overview").status_code == 401

    # Owner A accessing own dashboard -> 200
    ok_res = client.get(
        f"/api/dashboard/{tid_a}/overview",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert ok_res.status_code == 200

    # Owner A attempting cross-tenant IDOR on Tenant B -> 403 Forbidden
    idor_dash = client.get(
        f"/api/dashboard/{tid_b}/overview",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert idor_dash.status_code == 403

    idor_mode = client.patch(
        f"/api/dashboard/{tid_b}/mode",
        json={"automation_mode": "autopilot"},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert idor_mode.status_code == 403

    idor_kb = client.get(
        f"/api/onboarding/tenants/{tid_b}/knowledge",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert idor_kb.status_code == 403

    # Vendor A calling GET /api/onboarding/tenants only sees their own tenant
    list_res = client.get(
        "/api/onboarding/tenants",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert list_res.status_code == 200
    assert [t["id"] for t in list_res.json()] == [tid_a]


def test_founder_admin_rbac_protection() -> None:
    db = _AuthTestDB()
    client = _build_client(
        db,
        auth_required=True,
        founder_email="founder@zeroleak.ai",
        founder_secret="founder-top-secret",
    )

    # Register normal vendor and founder admin
    r_vendor = client.post(
        "/api/auth/register",
        json={
            "business_name": "Glow Spa",
            "owner_name": "Riya",
            "owner_email": "riya@glow.in",
            "owner_whatsapp_phone": "+919820000010",
            "password": "VendorPassword123!",
        },
    )
    r_admin = client.post(
        "/api/auth/register",
        json={
            "business_name": "ZeroLeak HQ",
            "owner_name": "Founder",
            "owner_email": "founder@zeroleak.ai",
            "owner_whatsapp_phone": "+919820000099",
            "password": "AdminPassword123!",
        },
    )
    vendor_token = r_vendor.json()["access_token"]
    admin_token = r_admin.json()["access_token"]
    assert r_admin.json()["tenant"]["role"] == "admin"
    client.cookies.clear()

    # Unauthenticated -> 401
    assert client.get("/api/admin/overview").status_code == 401
    # Regular vendor -> 403
    assert (
        client.get("/api/admin/overview", headers={"Authorization": f"Bearer {vendor_token}"}).status_code
        == 403
    )
    # Founder JWT -> 200
    assert (
        client.get("/api/admin/overview", headers={"Authorization": f"Bearer {admin_token}"}).status_code
        == 200
    )
    # X-Admin-Secret header -> 200
    assert (
        client.get("/api/admin/overview", headers={"X-Admin-Secret": "founder-top-secret"}).status_code
        == 200
    )


def test_public_visitor_session_endpoint() -> None:
    db = _AuthTestDB()
    tenant = Tenant(
        id=uuid.uuid4(),
        business_name="Radiant Skin Clinic",
        business_category="clinic",
        timezone="Asia/Kolkata",
        owner_name="Dr. Meera",
        owner_email="meera@radiant.in",
        owner_whatsapp_phone="+919820055555",
        public_slug="radiant-skin-clinic",
        role="vendor",
        automation_mode=AutomationMode.AUTOPILOT,
        plan_status=PlanStatus.TRIAL,
        created_at=datetime.now(UTC),
    )
    db.tenants.append(tenant)
    client = _build_client(db, auth_required=True)

    # Unknown slug -> 404
    assert client.post("/api/public/does-not-exist/session").status_code == 404

    # Known slug -> returns signed visitor token scoped to (tenant_id, visitor_id, slug)
    res = client.post("/api/public/radiant-skin-clinic/session")
    assert res.status_code == 200
    body = res.json()
    assert body["slug"] == "radiant-skin-clinic"
    assert body["tenant_id"] == str(tenant.id)
    assert body["visitor_id"].startswith("web_")
    assert body["visitor_token"]


# ---------------------------------------------------------------------------
# Task 7.1: Close anonymous tenant listing & cookie session flow
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("auth_required", [True, False])
def test_anonymous_tenant_list_is_always_rejected(auth_required: bool) -> None:
    db = _AuthTestDB()
    db.tenants.append(
        Tenant(
            id=uuid.uuid4(),
            business_name="Private Clinic",
            business_category="clinic",
            timezone="Asia/Kolkata",
            owner_name="Dr. Private",
            owner_email="private@clinic.in",
            owner_whatsapp_phone="+919820000001",
            public_slug="private-clinic",
            role="vendor",
            automation_mode=AutomationMode.DRAFT,
            plan_status=PlanStatus.TRIAL,
            created_at=datetime.now(UTC),
        )
    )
    client = _build_client(db, auth_required=auth_required)

    res = client.get("/api/onboarding/tenants")
    assert res.status_code == 401
    assert "Private Clinic" not in res.text


def test_passwordless_tenant_create_blocked_when_auth_enforced() -> None:
    db = _AuthTestDB()
    client = _build_client(db, auth_required=True)

    res = client.post(
        "/api/onboarding/tenants",
        json={
            "business_name": "Squatter Salon",
            "owner_name": "Someone",
            "owner_email": "victim@salon.in",
            "owner_whatsapp_phone": "+919820000002",
        },
    )
    assert res.status_code == 403
    assert db.tenants == []


def test_cookie_session_me_and_logout() -> None:
    db = _AuthTestDB()
    client = _build_client(db, auth_required=True)
    # Production cookies are Secure: they are only sent back over https.
    client.base_url = "https://testserver"

    reg = client.post(
        "/api/auth/register",
        json={
            "business_name": "Cookie Dental",
            "owner_name": "Dr. Cookie",
            "owner_email": "cookie@dental.in",
            "owner_whatsapp_phone": "+919820000003",
            "password": "CookiePass123!",
        },
    )
    assert reg.status_code == 201
    tid = reg.json()["tenant"]["id"]

    # Session cookie alone (no Bearer header) authenticates /me and the tenant list.
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["id"] == tid
    listed = client.get("/api/onboarding/tenants")
    assert listed.status_code == 200
    assert [t["id"] for t in listed.json()] == [tid]

    out = client.post("/api/auth/logout")
    assert out.status_code == 200
    assert SESSION_COOKIE_NAME not in client.cookies
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/onboarding/tenants").status_code == 401


def test_unlimited_tester_registration_skips_invite_and_payment() -> None:
    from app.services.billing import FOUNDER_UNLIMITED_SUBSCRIPTION_ID, is_unlimited_account

    db = _AuthTestDB()
    client = _build_client(db, auth_required=True, invite_code="PILOT-ONLY")

    res = client.post(
        "/api/auth/register",
        json={
            "business_name": "Viraj Test Clinic",
            "owner_name": "Viraj",
            "owner_email": "viraj.gawari28@gmail.com",
            "owner_whatsapp_phone": "+919820000088",
            "password": "viraj2026",
        },
    )
    assert res.status_code == 201
    body = res.json()
    assert body["tenant"]["plan_status"] == "active"
    assert body["tenant"]["plan_tier"] == "business"
    assert len(db.tenants) == 1
    tenant = db.tenants[0]
    assert tenant.billing_subscription_id == FOUNDER_UNLIMITED_SUBSCRIPTION_ID
    assert is_unlimited_account(tenant) is True
