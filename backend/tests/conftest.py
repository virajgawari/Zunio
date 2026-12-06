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
