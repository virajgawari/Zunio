"""Health endpoint and core schema/config sanity tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.db import Base
from app.core.models import (  # noqa: F401
    Appointment,
    KnowledgeChunk,
    Lead,
    Message,
    Tenant,
)
from app.main import app


def test_health_returns_200() -> None:
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert isinstance(body["llm_fallback_order"], list)
    assert len(body["llm_fallback_order"]) >= 1


def test_orm_metadata_contains_all_five_core_tables() -> None:
    expected = {"tenants", "knowledge_chunks", "leads", "messages", "appointments"}
    assert expected.issubset(set(Base.metadata.tables.keys()))


def test_async_database_url_normalization() -> None:
    settings = get_settings()
    url, connect_args = settings.async_database_url
    assert url.startswith("postgresql+asyncpg://")
    assert "channel_binding" not in url
    assert "sslmode" not in url
    if "neon.tech" in url:
        assert connect_args.get("ssl") == "require"
