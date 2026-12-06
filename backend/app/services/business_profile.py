"""Business type defaults and null-safe readers (tests build tenants without a DB)."""

from __future__ import annotations

from typing import Any

BUSINESS_TYPES = ("services", "ecommerce", "restaurant", "retail", "other")

# type -> (booking_enabled, products_enabled)
TYPE_DEFAULTS: dict[str, tuple[bool, bool]] = {
    "services": (True, False),
    "ecommerce": (False, True),
    "restaurant": (True, True),
    "retail": (False, True),
    "other": (True, False),
}


def normalize_business_type(value: str | None) -> str:
    v = (value or "").strip().lower()
    return v if v in BUSINESS_TYPES else "services"


def apply_type_defaults(tenant: Any, business_type: str) -> None:
    bt = normalize_business_type(business_type)
    booking, products = TYPE_DEFAULTS[bt]
    tenant.business_type = bt
    tenant.booking_enabled = booking
    tenant.products_enabled = products


def booking_on(tenant: Any) -> bool:
    return getattr(tenant, "booking_enabled", None) is not False


def products_on(tenant: Any) -> bool:
    return getattr(tenant, "products_enabled", None) is True


def location_point(tenant: Any) -> tuple[float, float] | None:
    if getattr(tenant, "location_enabled", None) is False:
        return None
    lat, lon = getattr(tenant, "latitude", None), getattr(tenant, "longitude", None)
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
        return float(lat), float(lon)
    return None
