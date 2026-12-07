"""Tests for staff accounts (receptionist/admin), email invites, and /desk vs /dashboard RBAC."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import StaffUser, Tenant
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


class _StaffTestDB:
    def __init__(self) -> None:
        self.tenants: list[Tenant] = []
        self.staff_users: list[StaffUser] = []

    def add(self, obj: object) -> None:
        if isinstance(obj, Tenant):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self.tenants.append(obj)
        elif isinstance(obj, StaffUser):
            if obj.id is None:
                obj.id = uuid.uuid4()
            now = datetime.now(UTC)
            if obj.invited_at is None:
                obj.invited_at = now
            if obj.created_at is None:
                obj.created_at = now
            if obj.updated_at is None:
                obj.updated_at = now
            self.staff_users.append(obj)

    async def commit(self) -> None:
        return None

    async def refresh(self, _obj: object) -> None:
        return None

    async def delete(self, obj: object) -> None:
        if isinstance(obj, StaffUser):
            self.staff_users = [s for s in self.staff_users if s.id != obj.id]

    async def get(self, model: type[Any], ident: Any) -> Any:
        if model is Tenant:
            return next((t for t in self.tenants if t.id == ident), None)
        if model is StaffUser:
            return next((s for s in self.staff_users if s.id == ident), None)
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        params = stmt.compile().params
        vals = list(params.values())

        if "FROM staff_users" in sql:
            if "staff_users.email =" in sql and vals:
                email = str(vals[0]).lower()
                return _FakeResult([s for s in self.staff_users if s.email.lower() == email])
            if "staff_users.id =" in sql and len(vals) >= 2:
                sid, tid = vals[0], vals[1]
                return _FakeResult(
                    [s for s in self.staff_users if s.id == sid and s.tenant_id == tid]
                )
            if "staff_users.tenant_id =" in sql and vals:
                tid = vals[0]
                return _FakeResult([s for s in self.staff_users if s.tenant_id == tid])
            return _FakeResult(list(self.staff_users))

        if "FROM tenants" in sql:
            if "tenants.owner_email =" in sql and vals:
                email = str(vals[0]).lower()
                return _FakeResult([t for t in self.tenants if t.owner_email.lower() == email])
            if "tenants.id =" in sql and vals:
                tid = vals[0]
                return _FakeResult([t for t in self.tenants if t.id == tid])
            if "tenants.public_slug =" in sql and vals:
                slug = str(vals[0]).lower()
                return _FakeResult(
                    [t for t in self.tenants if (t.public_slug or "").lower() == slug]
                )
            return _FakeResult(list(self.tenants))

        return _FakeResult([])


def _build_client(db: _StaffTestDB) -> TestClient:
    app = create_app()

    async def _override_db():
        yield db

    def _override_settings() -> Settings:
        return Settings(
            app_env="test",
            secret_key="test-secret-key-at-least-32-bytes-long",
            invite_code="",
            web_base_url="http://localhost:3000",
        )

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = _override_settings
    return TestClient(app)


def _extract_token(invite_url: str) -> str:
    qs = parse_qs(urlparse(invite_url).query)
    return qs["token"][0]


def test_register_with_initial_staff_invite_accept_and_portal_rbac() -> None:
    db = _StaffTestDB()
    client = _build_client(db)

    reg = client.post(
        "/api/auth/register",
        json={
            "business_name": "SmileCare Dental",
            "business_category": "clinic",
            "owner_name": "Dr. Ananya",
            "owner_email": "ananya@smilecare.in",
            "owner_whatsapp_phone": "+919876543210",
            "password": "ownerpassword123",
            "initial_staff": [
                {
                    "name": "Priya Desk",
                    "email": "priya@smilecare.in",
                    "role": "receptionist",
                }
            ],
        },
    )
    assert reg.status_code == 201, reg.text
    body = reg.json()
    tenant_id = body["tenant"]["id"]
    owner_token = body["access_token"]
    assert len(body["invited_staff"]) == 1
    invite_url = body["invited_staff"][0]["invite_url"]
    invite_token = _extract_token(invite_url)

    # Invite info works before acceptance
    info = client.get(f"/api/auth/invite-info?token={invite_token}")
    assert info.status_code == 200
    assert info.json()["email"] == "priya@smilecare.in"
    assert info.json()["role"] == "receptionist"
    assert info.json()["business_name"] == "SmileCare Dental"

    # Receptionist cannot login before accepting invite
    pre_login = client.post(
        "/api/auth/login",
        json={"email": "priya@smilecare.in", "password": "staffpassword123", "portal": "desk"},
    )
    assert pre_login.status_code == 401

    # Accept invite sets password
    acc = client.post(
        "/api/auth/accept-invite",
        json={"token": invite_token, "new_password": "staffpassword123"},
    )
    assert acc.status_code == 200
    assert acc.json()["role"] == "receptionist"

    # Invite token is single-use
    reused = client.post(
        "/api/auth/accept-invite",
        json={"token": invite_token, "new_password": "anotherpassword123"},
    )
    assert reused.status_code == 400

    # Receptionist cannot log in to business portal
    biz_fail = client.post(
        "/api/auth/login",
        json={"email": "priya@smilecare.in", "password": "staffpassword123", "portal": "business"},
    )
    assert biz_fail.status_code == 403

    # Owner cannot log in to desk portal
    desk_owner_fail = client.post(
        "/api/auth/login",
        json={"email": "ananya@smilecare.in", "password": "ownerpassword123", "portal": "desk"},
    )
    assert desk_owner_fail.status_code == 403

    # Receptionist succeeds on desk portal
    desk_ok = client.post(
        "/api/auth/login",
        json={"email": "priya@smilecare.in", "password": "staffpassword123", "portal": "desk"},
    )
    assert desk_ok.status_code == 200, desk_ok.text
    desk_data = desk_ok.json()
    assert desk_data["tenant"]["staff_role"] == "receptionist"
    assert desk_data["tenant"]["staff_email"] == "priya@smilecare.in"
    staff_token = desk_data["access_token"]

    # Receptionist is blocked from /api/staff/{tenant_id} and /api/dashboard/{tenant_id}/overview
    staff_list_denied = client.get(
        f"/api/staff/{tenant_id}",
        headers={"Authorization": f"Bearer {staff_token}"},
    )
    assert staff_list_denied.status_code == 403

    dash_denied = client.get(
        f"/api/dashboard/{tenant_id}/overview",
        headers={"Authorization": f"Bearer {staff_token}"},
    )
    assert dash_denied.status_code == 403

    # Owner can list and deactivate the receptionist
    staff_list_ok = client.get(
        f"/api/staff/{tenant_id}",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert staff_list_ok.status_code == 200
    staff_id = staff_list_ok.json()[0]["id"]

    deact = client.patch(
        f"/api/staff/{tenant_id}/{staff_id}",
        json={"is_active": False},
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert deact.status_code == 200
    assert deact.json()["is_active"] is False

    # Deactivated receptionist session is rejected on /api/auth/me and /api/auth/login
    me_denied = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {staff_token}"},
    )
    assert me_denied.status_code == 401

    login_denied = client.post(
        "/api/auth/login",
        json={"email": "priya@smilecare.in", "password": "staffpassword123", "portal": "desk"},
    )
    assert login_denied.status_code == 401
