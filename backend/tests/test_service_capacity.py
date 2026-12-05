"""Tests for Task 7.5: per-service duration and parallel capacity."""

from __future__ import annotations

import asyncio
from datetime import datetime

from app.services.gcal import find_local_available_slots, resolve_service_duration
from tests.test_appointments import DAY_START, IST, _setup


def _slots(db, tenant, minutes: int = 30) -> list[tuple[str, str]]:  # type: ignore[no-untyped-def]
    slots = asyncio.run(
        find_local_available_slots(
            db, tenant, start_from=DAY_START, days_ahead=1, max_slots=50,
            slot_duration_minutes=minutes,
        )
    )
    fmt = "%H:%M"
    return [
        (
            datetime.fromisoformat(s.start_iso).astimezone(IST).strftime(fmt),
            datetime.fromisoformat(s.end_iso).astimezone(IST).strftime(fmt),
        )
        for s in slots
    ]


def test_resolve_service_duration_prefers_longest_keyword() -> None:
    _client, _db, t1, _t2, _h1, _h2 = _setup()
    t1.service_catalog = [
        {"service_keyword": "hair", "duration_minutes": 45},
        {"service_keyword": "hair colour", "duration_minutes": 180},
    ]
    assert resolve_service_duration(t1, "Hair colour + wash") == 180
    assert resolve_service_duration(t1, "hair cut") == 45
    assert resolve_service_duration(t1, "facial") == 30
    assert resolve_service_duration(t1, None) == 30


def test_three_hour_service_gets_three_hour_slots() -> None:
    _client, db, t1, _t2, _h1, _h2 = _setup()
    t1.working_hours = {"mon": ["10:00", "14:00"]}
    t1.service_catalog = [{"service_keyword": "keratin", "duration_minutes": 180}]
    minutes = resolve_service_duration(t1, "Keratin treatment")
    assert _slots(db, t1, minutes) == [
        ("10:00", "13:00"),
        ("10:30", "13:30"),
        ("11:00", "14:00"),
    ]


def test_capacity_two_allows_two_overlapping_bookings_then_blocks_third() -> None:
    client, db, t1, _t2, h1, _h2 = _setup()
    t1.capacity = 2
    url = f"/api/dashboard/{t1.id}/appointments"
    base = {
        "kind": "booking",
        "start_iso": "2027-01-04T10:00:00",
        "duration_minutes": 30,
        "customer_name": "A",
        "customer_phone": "9820011111",
    }
    assert client.post(url, json=base, headers=h1).status_code == 201
    assert ("10:00", "10:30") in _slots(db, t1)  # one chair still free
    assert client.post(url, json={**base, "customer_name": "B"}, headers=h1).status_code == 201
    assert ("10:00", "10:30") not in _slots(db, t1)
    assert client.post(url, json={**base, "customer_name": "C"}, headers=h1).status_code == 409


def test_block_removes_slot_regardless_of_capacity() -> None:
    client, db, t1, _t2, h1, _h2 = _setup()
    t1.capacity = 5
    res = client.post(
        f"/api/dashboard/{t1.id}/appointments",
        json={"kind": "block", "start_iso": "2027-01-04T10:00:00", "end_iso": "2027-01-04T11:00:00"},
        headers=h1,
    )
    assert res.status_code == 201, res.text
    starts = [s for s, _e in _slots(db, t1)]
    assert starts == ["11:00", "11:30"]
    booking = client.post(
        f"/api/dashboard/{t1.id}/appointments",
        json={
            "start_iso": "2027-01-04T10:30:00",
            "duration_minutes": 30,
            "customer_name": "A",
            "customer_phone": "9820011111",
        },
        headers=h1,
    )
    assert booking.status_code == 409


def test_services_api_roundtrip_and_validation() -> None:
    client, _db, t1, _t2, h1, h2 = _setup()
    url = f"/api/onboarding/tenants/{t1.id}/services"
    put = client.put(
        url,
        json={
            "services": [
                {"service_keyword": " Keratin ", "duration_minutes": 180},
                {"service_keyword": "keratin", "duration_minutes": 60},
            ],
            "capacity": 3,
        },
        headers=h1,
    )
    assert put.status_code == 200, put.text
    assert put.json()["services"] == [{"service_keyword": "Keratin", "duration_minutes": 180}]
    assert put.json()["capacity"] == 3
    got = client.get(url, headers=h1).json()
    assert got["capacity"] == 3 and len(got["services"]) == 1

    bad = client.put(url, json={"services": [], "capacity": 0}, headers=h1)
    assert bad.status_code == 422
    assert client.get(url, headers=h2).status_code == 403
