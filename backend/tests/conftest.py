"""Shared test fixtures.

record_usage opens its own session on the real DATABASE_URL, so without this
every pytest run inserts fake usage_events rows into the live database and
skews the admin console's cost/health numbers. Make it a no-op in tests.
Tests that exercise usage recording itself can re-patch the name they need.
"""

from __future__ import annotations

import pytest

_MODULES = (
    "app.services.usage",
    "app.services.embeddings",
    "app.services.ingestion",
    "app.services.llm_client",
    "app.services.notify",
    "app.services.whatsapp_v4",
)


@pytest.fixture(autouse=True)
def _no_usage_events_in_real_db(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _noop(*args: object, **kwargs: object) -> None:
        return None

    for name in _MODULES:
        monkeypatch.setattr(f"{name}.record_usage", _noop)


@pytest.fixture(autouse=True)
def _no_quota_query_in_fake_sessions(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """Orchestrator tests use fake sessions that can't run the monthly reply COUNT.

    Default to 0 replies used; mark a test `@pytest.mark.real_quota` to exercise the real query.
    """
    if request.node.get_closest_marker("real_quota"):
        return

    async def _zero(*args: object, **kwargs: object) -> int:
        return 0

    monkeypatch.setattr("app.core.rate_limit.count_ai_replies_this_month", _zero)


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    from app.core.rate_limit import rate_limiter

    rate_limiter.reset()


@pytest.fixture(autouse=True)
def _reset_llm_provider_health() -> None:
    from app.services.llm_client import reset_provider_health

    reset_provider_health()


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "real_quota: use the real reply-count query")
