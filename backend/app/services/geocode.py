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


async def geocode_address(address: str) -> tuple[float, float] | None:
    """Return (lat, lon) or None on any failure."""
    global _last_call
    settings = get_settings()
    key = " ".join((address or "").lower().split())
    if not key or not settings.geocoding_enabled:
        return None
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    params = {"q": address.strip(), "format": "jsonv2", "limit": "1"}
    if settings.nominatim_email:
        params["email"] = settings.nominatim_email
    result: tuple[float, float] | None = None
    async with _lock:
        wait = MIN_INTERVAL - (time.monotonic() - _last_call)
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(
                    f"{settings.nominatim_base_url.rstrip('/')}/search",
                    params=params,
                    headers={"User-Agent": settings.nominatim_user_agent},
                )
                resp.raise_for_status()
                data = resp.json()
            if data:
                lat, lon = float(data[0]["lat"]), float(data[0]["lon"])
                if -90 <= lat <= 90 and -180 <= lon <= 180:
                    result = (lat, lon)
        except Exception:  # noqa: BLE001 - geocoding is best effort
            return None
        finally:
            _last_call = time.monotonic()
    _cache[key] = result
    while len(_cache) > CACHE_SIZE:
        _cache.popitem(last=False)
    return result
