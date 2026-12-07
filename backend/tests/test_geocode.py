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


async def test_geocode_address_strips_leading_unit_segment_on_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []

    class _SeqResp:
        def __init__(self, data: object) -> None:
            self._data = data

        def raise_for_status(self) -> None:
            return None

        def json(self) -> object:
            return self._data

    class _SeqClient:
        def __init__(self, *a: object, **k: object) -> None:
            pass

        async def __aenter__(self) -> _SeqClient:
            return self

        async def __aexit__(self, *a: object) -> None:
            return None

        async def get(self, url: str, params: dict, headers: dict) -> _SeqResp:
            calls.append(params)
            if params.get("q") == "MG Road, Bengaluru, 560001":
                return _SeqResp([{"lat": "12.975", "lon": "77.605"}])
            return _SeqResp([])

    monkeypatch.setattr(geocode.httpx, "AsyncClient", _SeqClient)
    res = await geocode.geocode_address("Shop 4, MG Road, Bengaluru, 560001")
    assert res == (12.975, 77.605)
    assert [c.get("q") for c in calls] == [
        "Shop 4, MG Road, Bengaluru, 560001",
        "MG Road, Bengaluru, 560001",
    ]


async def test_geocode_structured_address_uses_structured_then_fallbacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict] = []

    class _SeqResp:
        def __init__(self, data: object) -> None:
            self._data = data

        def raise_for_status(self) -> None:
            return None

        def json(self) -> object:
            return self._data

    class _SeqClient:
        def __init__(self, *a: object, **k: object) -> None:
            pass

        async def __aenter__(self) -> _SeqClient:
            return self

        async def __aexit__(self, *a: object) -> None:
            return None

        async def get(self, url: str, params: dict, headers: dict) -> _SeqResp:
            calls.append(params)
            # Fail structured & street q, succeed on city/postal fallback
            if params.get("q") == "Bengaluru, Karnataka, 560001, India":
                return _SeqResp([{"lat": "12.9716", "lon": "77.5946"}])
            return _SeqResp([])

    monkeypatch.setattr(geocode.httpx, "AsyncClient", _SeqClient)
    res = await geocode.geocode_structured_address(
        street="Unknown Lane",
        city="Bengaluru",
        state="Karnataka",
        postal_code="560001",
        country="India",
    )
    assert res == (12.9716, 77.5946)
    assert calls[0]["street"] == "Unknown Lane"
    assert calls[0]["postalcode"] == "560001"
    assert calls[1]["q"] == "Unknown Lane, Bengaluru, Karnataka, 560001, India"
    assert calls[2]["q"] == "Bengaluru, Karnataka, 560001, India"
