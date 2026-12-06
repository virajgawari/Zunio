"""Forgot / reset password flow."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.api.auth as auth_api
from app.core.auth import (
    create_access_token,
    create_password_reset_token,
    hash_password,
    verify_password,
    verify_password_reset_token,
)
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import Tenant
from app.core.rate_limit import rate_limiter
from app.main import create_app

EMAIL = "owner@example.com"
SECRET = "test-secret-key-for-reset-tests-0123456789"


class _Result:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalar_one_or_none(self) -> Any:
        return self._items[0] if self._items else None


class _DB:
    def __init__(self, tenants: list[Tenant]) -> None:
        self.tenants = tenants
        self.commits = 0

    async def execute(self, stmt: Any) -> _Result:
        # The only query the forgot-password endpoint runs filters on owner_email.
        wanted = next(iter(stmt.compile().params.values()))
        return _Result([t for t in self.tenants if t.owner_email == wanted])

    async def get(self, model: Any, ident: Any) -> Any:
        return next((t for t in self.tenants if t.id == ident), None)

    async def commit(self) -> None:
        self.commits += 1


def _tenant(password: str = "old-password-1") -> Tenant:
    t = Tenant()
    t.id = uuid.uuid4()
    t.owner_email = EMAIL
    t.owner_name = "Owner"
    t.owner_password_hash = hash_password(password)
    return t


def _settings(**kw: Any) -> Settings:
    return Settings(secret_key=SECRET, app_env="development", resend_api_key="re_test", **kw)


@pytest.fixture
def env():
    rate_limiter.reset()
    tenant = _tenant()
    db = _DB([tenant])
    settings = _settings()
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: settings
    sent: list[Any] = []

    async def fake_send(email: Any, *, settings: Settings, http_client: Any = None) -> bool:
        sent.append(email)
        return True

    original = auth_api.send_owner_email
    auth_api.send_owner_email = fake_send
    yield TestClient(app), tenant, db, settings, sent
    auth_api.send_owner_email = original
    rate_limiter.reset()


def test_token_round_trip_and_single_use() -> None:
    s = _settings()
    t = _tenant()
    token = create_password_reset_token(tenant_id=t.id, password_hash=t.owner_password_hash, settings=s)
    assert verify_password_reset_token(token, t.owner_password_hash, s) == t.id
    with pytest.raises(ValueError):
        verify_password_reset_token(token, hash_password("another-pass-2"), s)


def test_expired_token_rejected() -> None:
    s = _settings()
    t = _tenant()
    token = create_password_reset_token(tenant_id=t.id, password_hash=t.owner_password_hash, settings=s)
    import app.core.auth as core_auth

    original = core_auth.PASSWORD_RESET_TTL_MINUTES
    core_auth.PASSWORD_RESET_TTL_MINUTES = -1
    try:
        expired = create_password_reset_token(
            tenant_id=t.id, password_hash=t.owner_password_hash, settings=s
        )
    finally:
        core_auth.PASSWORD_RESET_TTL_MINUTES = original
    assert verify_password_reset_token(token, t.owner_password_hash, s) == t.id
    with pytest.raises(ValueError):
        verify_password_reset_token(expired, t.owner_password_hash, s)


def test_access_token_is_not_a_reset_token() -> None:
    s = _settings()
    t = _tenant()
    access = create_access_token(tenant_id=t.id, email=EMAIL, settings=s)
    with pytest.raises(ValueError):
        verify_password_reset_token(access, t.owner_password_hash, s)


def test_forgot_password_same_response_and_email_only_for_known(env) -> None:
    client, _tenant_obj, _db, _s, sent = env
    known = client.post("/api/auth/forgot-password", json={"email": EMAIL})
    unknown = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    assert len(sent) == 1
    assert sent[0].to == EMAIL
    assert "/reset-password?token=" in sent[0].body


def test_reset_password_updates_hash_and_link_is_single_use(env) -> None:
    client, tenant, db, settings, sent = env
    client.post("/api/auth/forgot-password", json={"email": EMAIL})
    token = sent[0].body.split("token=")[1].split()[0]

    ok = client.post(
        "/api/auth/reset-password", json={"token": token, "new_password": "brand-new-pass-9"}
    )
    assert ok.status_code == 200
    assert db.commits == 1
    assert verify_password("brand-new-pass-9", tenant.owner_password_hash)
    assert not verify_password("old-password-1", tenant.owner_password_hash)

    again = client.post(
        "/api/auth/reset-password", json={"token": token, "new_password": "another-pass-77"}
    )
    assert again.status_code == 400
    assert verify_password("brand-new-pass-9", tenant.owner_password_hash)


def test_reset_password_rejects_garbage_and_short_password(env) -> None:
    client, *_ = env
    bad = client.post(
        "/api/auth/reset-password", json={"token": "not-a-real-token", "new_password": "longenough1"}
    )
    assert bad.status_code == 400
    short = client.post(
        "/api/auth/reset-password", json={"token": "x" * 20, "new_password": "short"}
    )
    assert short.status_code == 422


def test_forgot_password_rate_limited_per_email(env) -> None:
    client, *_ = env
    codes = [
        client.post("/api/auth/forgot-password", json={"email": EMAIL}).status_code
        for _ in range(4)
    ]
    assert codes == [200, 200, 200, 429]
