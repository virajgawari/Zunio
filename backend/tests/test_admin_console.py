"""Founder admin console: RBAC on every route, suspend/plan actions, audit rows."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.core.auth import create_access_token
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import AdminAuditLog, AutomationMode, PlanStatus, Tenant
from app.main import create_app

SETTINGS = Settings(
    app_env="production",
    auth_required=True,
    secret_key="test-jwt-signing-secret-32-bytes-long",
    founder_admin_email="founder@zeroleak.ai",
    founder_admin_secret="super-admin-secret",
)
TID = uuid.uuid4()


class _Res:
    def __init__(self, rows: list[Any] | None = None) -> None:
        self._rows = rows or []

    def all(self) -> list[Any]:
        return self._rows

    def scalars(self) -> _Res:
        return self

    def scalar_one(self) -> Any:
        return 0

    def one(self) -> Any:
        return (0, 0)


class _DB:
    def __init__(self, tenant: Tenant | None) -> None:
        self.tenant = tenant
        self.added: list[Any] = []
        self.committed = False
        self.compiled: list[str] = []

    async def get(self, model: Any, ident: Any) -> Any:
        return self.tenant if model is Tenant else None

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    async def commit(self) -> None:
        self.committed = True

    async def execute(self, stmt: Any) -> _Res:
        # Compiling proves each query is valid Postgres SQL.
        self.compiled.append(str(stmt.compile(dialect=postgresql.dialect())))
        return _Res()


def _tenant() -> Tenant:
    return Tenant(
        id=TID,
        business_name="Smile",
        owner_name="A",
        owner_email="a@smile.in",
        owner_whatsapp_phone="+910000000000",
        automation_mode=AutomationMode.DRAFT,
        plan_tier="starter",
        plan_status=PlanStatus.ACTIVE,
        monthly_token_cap=500000,
        is_suspended=False,
    )


def _client(db: _DB) -> TestClient:
    app = create_app()

    async def _db():
        yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    return TestClient(app)


ADMIN = {"X-Admin-Secret": "super-admin-secret"}
GETS = [
    "/api/admin/costs",
    "/api/admin/tenants",
    f"/api/admin/tenants/{TID}",
    f"/api/admin/tenants/{TID}/leads",
    f"/api/admin/tenants/{TID}/leads/{uuid.uuid4()}/messages",
    "/api/admin/health",
    "/api/admin/audit",
]


@pytest.mark.parametrize("path", GETS)
def test_non_admin_forbidden_and_anonymous_unauthorized(path: str) -> None:
    c = _client(_DB(_tenant()))
    vendor = create_access_token(tenant_id=TID, email="a@smile.in", role="vendor", settings=SETTINGS)
    assert c.get(path, headers={"Authorization": f"Bearer {vendor}"}).status_code == 403
    assert c.get(path).status_code == 401


def test_write_routes_forbidden_for_vendor() -> None:
    c = _client(_DB(_tenant()))
    h = {
        "Authorization": "Bearer "
        + create_access_token(tenant_id=TID, email="a@smile.in", role="vendor", settings=SETTINGS)
    }
    assert c.post(f"/api/admin/tenants/{TID}/suspend", json={"reason": "abuse"}, headers=h).status_code == 403
    assert c.post(f"/api/admin/tenants/{TID}/reactivate", headers=h).status_code == 403
    assert c.patch(f"/api/admin/tenants/{TID}/plan", json={"plan_tier": "pro"}, headers=h).status_code == 403


@pytest.mark.parametrize("path", ["/api/admin/costs", "/api/admin/tenants", "/api/admin/health", "/api/admin/audit"])
def test_admin_queries_compile_and_run(path: str) -> None:
    db = _DB(_tenant())
    r = _client(db).get(path, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert db.compiled


@pytest.mark.parametrize("group", ["day", "provider", "model", "kind", "tenant"])
def test_costs_group_by_variants(group: str) -> None:
    r = _client(_DB(_tenant())).get(f"/api/admin/costs?group_by={group}", headers=ADMIN)
    assert r.status_code == 200, r.text


def test_suspend_and_reactivate_write_audit() -> None:
    t = _tenant()
    db = _DB(t)
    c = _client(db)
    assert c.post(f"/api/admin/tenants/{TID}/suspend", json={"reason": "non-payment"}, headers=ADMIN).status_code == 200
    assert t.is_suspended and t.suspended_reason == "non-payment" and t.suspended_at
    assert c.post(f"/api/admin/tenants/{TID}/reactivate", headers=ADMIN).status_code == 200
    assert not t.is_suspended and t.suspended_reason is None
    audits = [o for o in db.added if isinstance(o, AdminAuditLog)]
    assert [a.action for a in audits] == ["suspend", "reactivate"]


def test_plan_patch_validates_and_audits() -> None:
    t = _tenant()
    db = _DB(t)
    c = _client(db)
    assert c.patch(f"/api/admin/tenants/{TID}/plan", json={"plan_tier": "gold"}, headers=ADMIN).status_code == 422
    assert c.patch(f"/api/admin/tenants/{TID}/plan", json={"monthly_token_cap": 5}, headers=ADMIN).status_code == 422
    r = c.patch(
        f"/api/admin/tenants/{TID}/plan",
        json={"plan_tier": "PRO", "monthly_token_cap": 900000, "plan_status": "trial",
              "trial_ends_at": datetime(2027, 1, 1, tzinfo=UTC).isoformat()},
        headers=ADMIN,
    )
    assert r.status_code == 200, r.text
    assert (t.plan_tier, t.monthly_token_cap, t.plan_status) == ("growth", 900000, PlanStatus.TRIAL)
    audit = [o for o in db.added if isinstance(o, AdminAuditLog)][-1]
    assert audit.action == "change_plan" and audit.details["before"]["plan_tier"] == "starter"


def test_unknown_tenant_404() -> None:
    r = _client(_DB(None)).post(f"/api/admin/tenants/{TID}/suspend", json={"reason": "abuse"}, headers=ADMIN)
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# Impersonation
# ---------------------------------------------------------------------------

ADMIN_TID = uuid.uuid4()


def _admin_token() -> str:
    return create_access_token(tenant_id=ADMIN_TID, email="founder@zeroleak.ai", role="admin", settings=SETTINGS)


def test_impersonate_requires_session_cookie() -> None:
    c = _client(_DB(_tenant()))
    r = c.post(f"/api/admin/tenants/{TID}/impersonate", headers=ADMIN)
    assert r.status_code == 400


def test_impersonate_sets_vendor_token_and_audits() -> None:
    from app.core.auth import ADMIN_RETURN_COOKIE_NAME, SESSION_COOKIE_NAME, decode_access_token

    db = _DB(_tenant())
    c = _client(db)
    admin = _admin_token()
    c.cookies.set(SESSION_COOKIE_NAME, admin, domain="testserver.local", path="/")
    r = c.post(f"/api/admin/tenants/{TID}/impersonate")
    assert r.status_code == 200, r.text
    claims = decode_access_token(c.cookies.get(SESSION_COOKIE_NAME), SETTINGS)
    assert claims.role == "vendor" and claims.tenant_id == TID and claims.imp == "founder@zeroleak.ai"
    assert c.cookies.get(ADMIN_RETURN_COOKIE_NAME) == admin
    assert [a.action for a in db.added if isinstance(a, AdminAuditLog)] == ["impersonate"]
    # Impersonated session can never reach admin routes, and /me reports it.
    # (cookies are Secure in production, so replay the token as a bearer header)
    imp_token = c.cookies.get(SESSION_COOKIE_NAME)
    assert c.get("/api/admin/tenants", headers={"Authorization": f"Bearer {imp_token}"}).status_code == 403


def test_impersonation_token_blocked_even_for_founder_email() -> None:
    tok = create_access_token(
        tenant_id=TID, email="founder@zeroleak.ai", role="admin", settings=SETTINGS,
        impersonated_by="founder@zeroleak.ai",
    )
    c = _client(_DB(_tenant()))
    assert c.get("/api/admin/tenants", headers={"Authorization": f"Bearer {tok}"}).status_code == 403


def test_stop_impersonation_restores_admin() -> None:
    from app.core.auth import ADMIN_RETURN_COOKIE_NAME, SESSION_COOKIE_NAME

    admin_tenant = _tenant()
    admin_tenant.id = ADMIN_TID
    admin_tenant.business_category = "other"
    admin_tenant.timezone = "Asia/Kolkata"
    admin_tenant.whatsapp_connected = False
    admin_tenant.gcal_connected = False
    admin_tenant.working_hours = {}
    c = _client(_DB(admin_tenant))
    assert c.post("/api/auth/stop-impersonation").status_code == 400
    admin = _admin_token()
    c.cookies.set(ADMIN_RETURN_COOKIE_NAME, admin, domain="testserver.local", path="/")
    r = c.post("/api/auth/stop-impersonation")
    assert r.status_code == 200, r.text
    assert c.cookies.get(SESSION_COOKIE_NAME) == admin


def test_stop_impersonation_rejects_non_admin_return_cookie() -> None:
    from app.core.auth import ADMIN_RETURN_COOKIE_NAME

    c = _client(_DB(_tenant()))
    vendor = create_access_token(tenant_id=TID, email="a@smile.in", role="vendor", settings=SETTINGS)
    c.cookies.set(ADMIN_RETURN_COOKIE_NAME, vendor, domain="testserver.local", path="/")
    assert c.post("/api/auth/stop-impersonation").status_code == 403
