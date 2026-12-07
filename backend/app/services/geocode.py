"""Address -> (lat, lon) via OpenStreetMap Nominatim. Only called from the profile PATCH."""

from __future__ import annotations

import asyncio
import time
from collections import OrderedDict

import httpx

from app.core.config import get_settings

MIN_INTERVAL = 1.1
CACHE_SIZE = 256
_cache: OrderedDict[str, tuple[float, float] | None] = OrderedDict()
_lock = asyncio.Lock()
_last_call = 0.0


async def _nominatim_search(params: dict[str, str]) -> tuple[float, float] | None:
    """Execute one rate-limited Nominatim search and return (lat, lon) or None."""
    global _last_call
    settings = get_settings()
    if not settings.geocoding_enabled:
        return None
    query_params = {**params, "format": "jsonv2", "limit": "1"}
    if settings.nominatim_email:
        query_params["email"] = settings.nominatim_email
    async with _lock:
        wait = MIN_INTERVAL - (time.monotonic() - _last_call)
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(
                    f"{settings.nominatim_base_url.rstrip('/')}/search",
                    params=query_params,
                    headers={"User-Agent": settings.nominatim_user_agent},
                )
                resp.raise_for_status()
                data = resp.json()
            if data:
                lat, lon = float(data[0]["lat"]), float(data[0]["lon"])
                if -90 <= lat <= 90 and -180 <= lon <= 180:
                    return (lat, lon)
        except Exception:  # noqa: BLE001 - geocoding is best effort
            return None
        finally:
            _last_call = time.monotonic()
    return None


def _cache_set(key: str, value: tuple[float, float] | None) -> None:
    _cache[key] = value
    while len(_cache) > CACHE_SIZE:
        _cache.popitem(last=False)


async def geocode_address(address: str) -> tuple[float, float] | None:
    """Return (lat, lon) or None on any failure."""
    settings = get_settings()
    key = " ".join((address or "").lower().split())
    if not key or not settings.geocoding_enabled:
        return None
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]

    result = await _nominatim_search({"q": address.strip()})
    if result is None:
        parts = [p.strip() for p in address.split(",") if p.strip()]
        # Strip leading unit/floor/building segments if full string failed.
        for drop in (1, 2):
            if len(parts) - drop >= 2:
                result = await _nominatim_search({"q": ", ".join(parts[drop:])})
                if result is not None:
                    break

    _cache_set(key, result)
    return result


async def geocode_structured_address(
    *,
    street: str = "",
    city: str = "",
    state: str = "",
    postal_code: str = "",
    country: str = "",
    fallback_query: str = "",
) -> tuple[float, float] | None:
    """Geocode structured address fields with progressive Nominatim fallbacks."""
    settings = get_settings()
    if not settings.geocoding_enabled:
        return None

    s_street = " ".join(street.split())
    s_city = " ".join(city.split())
    s_state = " ".join(state.split())
    s_postal = " ".join(postal_code.split())
    s_country = " ".join(country.split())
    s_fallback = " ".join(fallback_query.split())

    cache_key = "struct:" + "|".join(
        p.lower() for p in (s_street, s_city, s_state, s_postal, s_country, s_fallback)
    )
    if cache_key == "struct:|||||":
        return None
    if cache_key in _cache:
        _cache.move_to_end(cache_key)
        return _cache[cache_key]

    result: tuple[float, float] | None = None
    tried_queries: set[str] = set()

    structured_fields = {
        k: v
        for k, v in (
            ("street", s_street),
            ("city", s_city),
            ("state", s_state),
            ("postalcode", s_postal),
            ("country", s_country),
        )
        if v
    }
    if len(structured_fields) >= 2:
        result = await _nominatim_search(structured_fields)

    if result is None:
        clean_q = ", ".join(p for p in (s_street, s_city, s_state, s_postal, s_country) if p)
        if clean_q:
            tried_queries.add(clean_q.lower())
            result = await _nominatim_search({"q": clean_q})

    if result is None and (s_city or s_postal):
        city_q = ", ".join(p for p in (s_city, s_state, s_postal, s_country) if p)
        if city_q and city_q.lower() not in tried_queries:
            tried_queries.add(city_q.lower())
            result = await _nominatim_search({"q": city_q})

    if result is None and s_fallback and s_fallback.lower() not in tried_queries:
        result = await _nominatim_search({"q": s_fallback})

    _cache_set(cache_key, result)
    return result
