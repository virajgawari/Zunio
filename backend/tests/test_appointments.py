"""Tests for Task 7.3: owner appointments view (walk-ins, blocks, cancel, reschedule)."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from app.core.auth import create_access_token
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.core.models import (
    Appointment,
    AppointmentStatus,
    AutomationMode,
    PlanStatus,
    Tenant,
)
from app.main import create_app
from app.services.gcal import find_local_available_slots

IST = ZoneInfo("Asia/Kolkata")
# Monday 2027-01-04, working hours 10:00-12:00 -> four 30-min slots.
DAY_START = datetime(2027, 1, 4, 9, 0, tzinfo=IST)


class _FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalar_one_or_none(self) -> Any:
        return self._items[0] if self._items else None

    def scalars(self) -> _FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._items)


class _ApptDB:
    def __init__(self, tenants: list[Tenant]) -> None:
        self.tenants = list(tenants)
        self.appointments: list[Appointment] = []

    def add(self, obj: object) -> None:
        if isinstance(obj, Appointment):
            self.appointments.append(obj)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        params = stmt.compile().params

        if "FROM tenants" in sql:
            tid = next((v for k, v in params.items() if k.startswith("id")), None)
            return _FakeResult([t for t in self.tenants if tid is None or t.id == tid])

        if "FROM appointments" in sql:
            aid = next((v for k, v in params.items() if k.startswith("id")), None)
            tid = next((v for k, v in params.items() if "tenant_id" in k), None)
            st = next((v for k, v in params.items() if k.startswith("status")), None)
            return _FakeResult(
                [
                    a
                    for a in self.appointments
                    if (aid is None or a.id == aid)
                    and (tid is None or a.tenant_id == tid)
                    and (
                        st is None
                        or (a.status in st if isinstance(st, (list, tuple, set)) else a.status == st)
                    )
                ]
            )

        if "FROM leads" in sql:
            return _FakeResult([])

        return _FakeResult([])


def _tenant(name: str, email: str, slug: str) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name=name,
        business_category="salon",
        timezone="Asia/Kolkata",
        owner_name="Owner",
        owner_email=email,
        owner_whatsapp_phone="+919820012345",
        public_slug=slug,
        working_hours={"mon": ["10:00", "12:00"]},
        automation_mode=AutomationMode.DRAFT,
        plan_status=PlanStatus.TRIAL,
        created_at=datetime.now(UTC),
    )


def _setup() -> tuple[TestClient, _ApptDB, Tenant, Tenant, dict[str, str], dict[str, str]]:
    t1 = _tenant("Glow Salon", "glow@salon.in", "glow-salon")
    t2 = _tenant("Other Salon", "other@salon.in", "other-salon")
    settings = Settings(auth_required=True, secret_key="appt-test-secret-key")
    db = _ApptDB([t1, t2])
    app = create_app()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: settings
    tok1 = create_access_token(tenant_id=t1.id, email=t1.owner_email, settings=settings)
    tok2 = create_access_token(tenant_id=t2.id, email=t2.owner_email, settings=settings)
    return (
        TestClient(app),
        db,
        t1,
        t2,
        {"Authorization": f"Bearer {tok1}"},
        {"Authorization": f"Bearer {tok2}"},
    )


def _slot_starts(db: _ApptDB, tenant: Tenant) -> list[str]:
    slots = asyncio.run(
        find_local_available_slots(
            db, tenant, start_from=DAY_START, days_ahead=1, max_slots=20  # type: ignore[arg-type]
        )
    )
    return [datetime.fromisoformat(s.start_iso).astimezone(IST).strftime("%H:%M") for s in slots]


def test_walk_in_removes_slot_and_cancel_frees_it() -> None:
    client, db, t1, _t2, h1, _h2 = _setup()
    assert _slot_starts(db, t1) == ["10:00", "10:30", "11:00", "11:30"]

    res = client.post(
        f"/api/dashboard/{t1.id}/appointments",
        json={
            "kind": "booking",
            "start_iso": "2027-01-04T10:30:00",
            "duration_minutes": 30,
            "service_name": "Haircut",
            "customer_name": "Riya",
            "customer_phone": "9820011111",
        },
        headers=h1,
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["source"] == "manual" and body["kind"] == "booking"
    assert body["customer_phone"].endswith("9820011111")
    assert "10:30" not in _slot_starts(db, t1)

    listed = client.get(
        f"/api/dashboard/{t1.id}/appointments",
        params={"start": "2027-01-04T00:00:00", "days": 1},
        headers=h1,
    )
    assert listed.status_code == 200
    assert [i["id"] for i in listed.json()["items"]] == [body["id"]]

    cancel = client.post(f"/api/dashboard/{t1.id}/appointments/{body['id']}/cancel", headers=h1)
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "cancelled"
    assert "10:30" in _slot_starts(db, t1)


def test_block_removes_slots() -> None:
    client, db, t1, _t2, h1, _h2 = _setup()
    res = client.post(
        f"/api/dashboard/{t1.id}/appointments",
        json={"kind": "block", "start_iso": "2027-01-04T10:00:00", "end_iso": "2027-01-04T11:00:00"},
        headers=h1,
    )
    assert res.status_code == 201, res.text
    assert res.json()["service_name"] == "Blocked"
    assert _slot_starts(db, t1) == ["11:00", "11:30"]


def test_overlap_and_reschedule_conflict_return_409() -> None:
    client, _db, t1, _t2, h1, _h2 = _setup()
    base = {"kind": "booking", "duration_minutes": 30, "customer_name": "A", "customer_phone": "9820011111"}
    a = client.post(
        f"/api/dashboard/{t1.id}/appointments", json={**base, "start_iso": "2027-01-04T10:00:00"}, headers=h1
    )
    b = client.post(
        f"/api/dashboard/{t1.id}/appointments", json={**base, "start_iso": "2027-01-04T11:00:00"}, headers=h1
    )
    assert a.status_code == 201 and b.status_code == 201

    clash = client.post(
        f"/api/dashboard/{t1.id}/appointments", json={**base, "start_iso": "2027-01-04T10:15:00"}, headers=h1
    )
    assert clash.status_code == 409

    resched = client.patch(
        f"/api/dashboard/{t1.id}/appointments/{b.json()['id']}",
        json={"start_iso": "2027-01-04T10:00:00"},
        headers=h1,
    )
    assert resched.status_code == 409

    ok = client.patch(
        f"/api/dashboard/{t1.id}/appointments/{b.json()['id']}",
        json={"start_iso": "2027-01-04T11:30:00"},
        headers=h1,
    )
    assert ok.status_code == 200
    moved = datetime.fromisoformat(ok.json()["start_time"]).astimezone(IST)
    end = datetime.fromisoformat(ok.json()["end_time"]).astimezone(IST)
    assert (moved.hour, moved.minute) == (11, 30)
    assert (end - moved).total_seconds() == 1800  # length kept


def test_booking_requires_name_and_valid_phone() -> None:
    client, _db, t1, _t2, h1, _h2 = _setup()
    url = f"/api/dashboard/{t1.id}/appointments"
    no_name = client.post(
        url,
        json={"start_iso": "2027-01-04T10:00:00", "duration_minutes": 30, "customer_phone": "9820011111"},
        headers=h1,
    )
    assert no_name.status_code == 422
    bad_phone = client.post(
        url,
        json={
            "start_iso": "2027-01-04T10:00:00",
            "duration_minutes": 30,
            "customer_name": "Riya",
            "customer_phone": "12",
        },
        headers=h1,
    )
    assert bad_phone.status_code == 422


def test_cross_tenant_access_is_denied() -> None:
    client, _db, t1, t2, h1, h2 = _setup()
    created = client.post(
        f"/api/dashboard/{t1.id}/appointments",
        json={
            "start_iso": "2027-01-04T10:00:00",
            "duration_minutes": 30,
            "customer_name": "Riya",
            "customer_phone": "9820011111",
        },
        headers=h1,
    )
    appt_id = created.json()["id"]

    # Other owner on t1's path -> 403
    assert client.get(f"/api/dashboard/{t1.id}/appointments", headers=h2).status_code == 403
    assert (
        client.post(f"/api/dashboard/{t1.id}/appointments/{appt_id}/cancel", headers=h2).status_code
        == 403
    )
    # Other owner on their own path with t1's appointment id -> 404
    assert (
        client.post(f"/api/dashboard/{t2.id}/appointments/{appt_id}/cancel", headers=h2).status_code
        == 404
    )
