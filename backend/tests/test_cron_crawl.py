from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.cron import get_cron_crawl_runner
from app.core.config import Settings, get_settings
from app.main import create_app


def test_crawl_cron_requires_secret() -> None:
    calls = {"n": 0}

    async def _runner() -> dict[str, int]:
        calls["n"] += 1
        return {"advanced": 2}

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(cron_secret="s3cret")
    app.dependency_overrides[get_cron_crawl_runner] = lambda: _runner
    client = TestClient(app)

    assert client.post("/api/cron/crawl").status_code == 401
    assert client.post("/api/cron/crawl", headers={"X-Cron-Secret": "bad"}).status_code == 401
    assert calls["n"] == 0
    ok = client.post("/api/cron/crawl", headers={"X-Cron-Secret": "s3cret"})
    assert ok.status_code == 200
    assert ok.json() == {"status": "ok", "advanced": 2}
    assert calls["n"] == 1
