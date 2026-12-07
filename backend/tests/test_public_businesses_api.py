"""Tests for GET /api/public/businesses directory endpoint."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi.testclient import TestClient

from app.api.public_chat import get_public_rate_limiter
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import PlanStatus, Tenant
from app.core.rate_limit import SlidingWindowRateLimiter
from app.main import create_app


class _FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalars(self) -> _FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._items)


class _DirectoryDB:
    def __init__(self, tenants: list[Tenant]) -> None:
        self.tenants = list(tenants)

    async def execute(self, stmt: Any) -> _FakeResult:
        compiled = str(stmt)
        rows = [t for t in self.tenants if t.public_slug is not None]
        # Simple filter simulation when `q` is passed (ilike binds appear in compiled SQL)
        if "ILIKE" in compiled or "LIKE" in compiled.upper():
            # Extract bound params if available
            params = stmt.compile().params
            pattern = ""
            for val in params.values():
                if isinstance(val, str) and "%" in val:
                    pattern = val.strip("%").lower()
                    break
            if pattern:
                rows = [
                    t
                    for t in rows
                    if pattern in (t.business_name or "").lower()
                    or pattern in (t.business_category or "").lower()
                    or pattern in (t.public_slug or "").lower()
                ]
        rows.sort(key=lambda t: t.business_name.lower())
        return _FakeResult(rows)


def _make_tenant(
    *,
    name: str,
    category: str,
    slug: str | None,
    booking_mode: str = "token_queue",
) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name=name,
        business_category=category,
        public_slug=slug,
        owner_name="Secret Owner",
        owner_email="owner@secret.example",
        owner_whatsapp_phone="+919999900000",
        owner_password_hash="hashed-secret",
        timezone="Asia/Kolkata",
        working_hours={},
        plan_status=PlanStatus.TRIAL,
        booking_mode=booking_mode,
    )


def _build_client(tenants: list[Tenant]) -> TestClient:
    app = create_app()
    fake_db = _DirectoryDB(tenants)
    limiter = SlidingWindowRateLimiter()

    async def _override_db():
        yield fake_db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_public_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_settings] = lambda: Settings(
        app_env="test",
        auth_secret="test-secret-0123456789abcdef0123456789",
    )
    return TestClient(app)


def test_list_public_businesses_returns_only_slugged_and_public_safe_fields() -> None:
    tenants = [
        _make_tenant(name="SmileCraft Dental", category="dental clinic", slug="smilecraft"),
        _make_tenant(name="Asha Hair Studio", category="salon", slug="asha-salon", booking_mode="time_slots"),
        _make_tenant(name="Unpublished Draft", category="clinic", slug=None),
    ]
    client = _build_client(tenants)

    resp = client.get("/api/public/businesses")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["businesses"]) == 2
    # Sorted alphabetically by business_name
    assert [b["slug"] for b in body["businesses"]] == ["asha-salon", "smilecraft"]
    first = body["businesses"][0]
    assert first["business_name"] == "Asha Hair Studio"
    assert first["booking_mode"] == "time_slots"
    # Ensure no sensitive fields leak
    raw_text = resp.text
    assert "owner@secret.example" not in raw_text
    assert "9999900000" not in raw_text
    assert "hashed-secret" not in raw_text


def test_list_public_businesses_filters_by_query() -> None:
    tenants = [
        _make_tenant(name="SmileCraft Dental", category="dental clinic", slug="smilecraft"),
        _make_tenant(name="Asha Hair Studio", category="salon", slug="asha-salon"),
    ]
    client = _build_client(tenants)

    resp = client.get("/api/public/businesses?q=dental")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["businesses"]) == 1
    assert body["businesses"][0]["slug"] == "smilecraft"
