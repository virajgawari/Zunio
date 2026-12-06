"""Standalone founder admin login (no tenant)."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.auth import decode_access_token, hash_password
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.rate_limit import rate_limiter
from app.main import create_app

EMAIL = "founder@example.com"
PASSWORD = "correct-horse-battery-9"
SECRET = "test-secret-key-for-admin-login-0123456789"


class _DB:
    async def execute(self, stmt: Any) -> Any:  # pragma: no cover - must not be hit
        raise AssertionError("admin-login must not query the database")

    async def get(self, model: Any, ident: Any) -> Any:
        return None


def _client(**kw: Any) -> tuple[TestClient, Settings]:
    rate_limiter.reset()
    settings = Settings(secret_key=SECRET, app_env="development", **kw)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: _DB()
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app), settings


def _configured() -> tuple[TestClient, Settings]:
    return _client(
        founder_admin_email=EMAIL,
        founder_admin_password_hash=hash_password(PASSWORD),
    )


def test_login_success_issues_tenantless_admin_token() -> None:
    client, settings = _configured()
    r = client.post("/api/auth/admin-login", json={"email": EMAIL.upper(), "password": PASSWORD})
    assert r.status_code == 200
    body = r.json()
    assert body["tenant"] is None
    claims = decode_access_token(body["access_token"], settings)
    assert claims.tenant_id is None
    assert claims.role == "admin"
    assert body["expires_in"] > 0


def test_wrong_password_and_wrong_email_rejected() -> None:
    client, _ = _configured()
    assert client.post("/api/auth/admin-login", json={"email": EMAIL, "password": "nope-nope-1"}).status_code == 401
    assert client.post("/api/auth/admin-login", json={"email": "x@example.com", "password": PASSWORD}).status_code == 401


def test_unconfigured_returns_503() -> None:
    client, _ = _client(founder_admin_email="", founder_admin_password_hash="")
    r = client.post("/api/auth/admin-login", json={"email": EMAIL, "password": PASSWORD})
    assert r.status_code == 503


def test_rate_limited_after_five_attempts() -> None:
    client, _ = _configured()
    for _ in range(5):
        assert client.post("/api/auth/admin-login", json={"email": EMAIL, "password": "bad-pass-123"}).status_code == 401
    assert client.post("/api/auth/admin-login", json={"email": EMAIL, "password": PASSWORD}).status_code == 429


def test_me_rejects_tenantless_admin() -> None:
    client, _ = _configured()
    client.post("/api/auth/admin-login", json={"email": EMAIL, "password": PASSWORD})
    r = client.get("/api/auth/me")
    assert r.status_code == 401
    assert "No business session" in r.json()["detail"]
