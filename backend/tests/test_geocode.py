from __future__ import annotations

import pytest

from app.services import geocode


class _Resp:
    def __init__(self, data: object) -> None:
        self._data = data

    def raise_for_status(self) -> None:
        return None

    def json(self) -> object:
        return self._data


def _client(calls: list[dict], data: object = None, boom: bool = False):
    class _C:
        def __init__(self, *a: object, **k: object) -> None:
            pass

        async def __aenter__(self) -> _C:
            return self

        async def __aexit__(self, *a: object) -> None:
            return None

        async def get(self, url: str, params: dict, headers: dict) -> _Resp:
            calls.append({"url": url, "params": params, "headers": headers})
            if boom:
                raise RuntimeError("down")
            return _Resp(data)

    return _C


@pytest.fixture(autouse=True)
def _reset(monkeypatch: pytest.MonkeyPatch) -> None:
    geocode._cache.clear()
    monkeypatch.setattr(geocode, "MIN_INTERVAL", 0.0)


async def test_geocode_ok_sets_user_agent_and_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict] = []
    monkeypatch.setattr(
        geocode.httpx, "AsyncClient", _client(calls, [{"lat": "12.9", "lon": "77.5"}])
    )
    assert await geocode.geocode_address("MG Road, Bengaluru") == (12.9, 77.5)
    assert await geocode.geocode_address("mg road,  bengaluru") == (12.9, 77.5)
    assert len(calls) == 1
    assert calls[0]["headers"]["User-Agent"]


async def test_geocode_none_on_failure_and_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(geocode.httpx, "AsyncClient", _client([], boom=True))
    assert await geocode.geocode_address("nowhere") is None
    monkeypatch.setattr(geocode.httpx, "AsyncClient", _client([], data=[]))
    assert await geocode.geocode_address("empty result") is None
    assert await geocode.geocode_address("   ") is None
