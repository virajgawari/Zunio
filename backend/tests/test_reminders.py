"""Tests for Task 7.6: appointment reminders (windows, quiet hours, channels, idempotency)."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from fastapi.testclient import TestClient

from app.api.cron import get_cron_whatsapp_client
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
from app.services.reminders import (
    build_customer_message,
    due_reminders,
    in_quiet_hours,
    reminder_kind_due,
    run_reminder_batch,
)

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2027, 1, 4, 10, 0, tzinfo=IST)  # Monday 10:00 local, outside quiet hours


def _tenant(*, whatsapp: bool = False) -> Tenant:
    return Tenant(
        id=uuid.uuid4(),
        business_name="Glow Salon",
        business_category="salon",
        timezone="Asia/Kolkata",
        owner_name="Owner",
        owner_email="glow@salon.in",
        owner_whatsapp_phone="+919820012345",
        working_hours={},
        automation_mode=AutomationMode.DRAFT,
        plan_status=PlanStatus.TRIAL,
        whatsapp_phone_id="PNID" if whatsapp else None,
        whatsapp_access_token="tok" if whatsapp else None,
    )


def _appt(tenant: Tenant, start: datetime, **kw: Any) -> Appointment:
    return Appointment(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        lead_id=None,
        kind=kw.get("kind", "booking"),
        source="manual",
        customer_name=kw.get("customer_name", "Priya"),
        customer_phone=kw.get("customer_phone", "+919811122233"),
        service_name="Haircut",
        quoted_price=Decimal("500"),
        currency="INR",
        start_time=start,
        end_time=start + timedelta(minutes=30),
        status=kw.get("status", AppointmentStatus.CONFIRMED),
        reminder_day_before_sent_at=None,
        reminder_2h_sent_at=None,
    )


class _Rows:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def all(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


class _ReminderDB:
    def __init__(self, rows: list[tuple[Appointment, Tenant, Any]]) -> None:
        self.rows = rows
        self.commits = 0

    async def execute(self, stmt: Any) -> _Rows:
        return _Rows(self.rows)

    async def commit(self) -> None:
        self.commits += 1


class _FakeWA:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[dict[str, str]] = []
        self.fail = fail

    async def send_text_message(self, **kw: str) -> str:
        if self.fail:
            raise httpx.ConnectError("boom")
        self.sent.append(kw)
        return "wamid.1"


def _email_settings() -> Settings:
    return Settings(resend_api_key="re_test", notify_from_email="bot@zeroleak.test")


def _mock_resend(captured: list[dict[str, Any]], status: int = 200) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(status, json={"id": "email_1"})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# ---- windows & filters -----------------------------------------------------------


def test_day_before_window() -> None:
    t = _tenant()
    assert reminder_kind_due(_appt(t, NOW + timedelta(hours=24)), t, NOW) == "day_before"
    assert reminder_kind_due(_appt(t, NOW + timedelta(hours=20)), t, NOW) == "day_before"
    assert reminder_kind_due(_appt(t, NOW + timedelta(hours=29)), t, NOW) is None
    assert reminder_kind_due(_appt(t, NOW + timedelta(hours=10)), t, NOW) is None


def test_two_hour_window() -> None:
    t = _tenant()
    assert reminder_kind_due(_appt(t, NOW + timedelta(hours=2)), t, NOW) == "2h"
    assert reminder_kind_due(_appt(t, NOW + timedelta(minutes=95)), t, NOW) == "2h"
    assert reminder_kind_due(_appt(t, NOW + timedelta(hours=1)), t, NOW) is None
    assert reminder_kind_due(_appt(t, NOW - timedelta(hours=1)), t, NOW) is None


def test_cancelled_rescheduled_and_blocks_skipped() -> None:
    t = _tenant()
    start = NOW + timedelta(hours=24)
    assert reminder_kind_due(_appt(t, start, status=AppointmentStatus.CANCELLED), t, NOW) is None
    assert reminder_kind_due(_appt(t, start, status=AppointmentStatus.RESCHEDULED), t, NOW) is None
    assert reminder_kind_due(_appt(t, start, kind="block"), t, NOW) is None


def test_already_sent_not_due_again() -> None:
    t = _tenant()
    a = _appt(t, NOW + timedelta(hours=24))
    a.reminder_day_before_sent_at = NOW - timedelta(hours=1)
    assert reminder_kind_due(a, t, NOW) is None


def test_quiet_hours_defer_then_send() -> None:
    t = _tenant()
    late = datetime(2027, 1, 4, 22, 0, tzinfo=IST)
    early = datetime(2027, 1, 5, 7, 59, tzinfo=IST)
    assert in_quiet_hours(late, t.timezone)
    assert in_quiet_hours(early, t.timezone)
    assert not in_quiet_hours(NOW, t.timezone)

    # Appointment Wed 10:00: at Tue 07:00 (27h ahead) it is quiet -> deferred, not dropped;
    # at Tue 08:00 (26h ahead) the window is still open -> sent.
    a = _appt(t, datetime(2027, 1, 6, 10, 0, tzinfo=IST))
    assert reminder_kind_due(a, t, datetime(2027, 1, 5, 7, 0, tzinfo=IST)) is None
    assert reminder_kind_due(a, t, datetime(2027, 1, 5, 8, 0, tzinfo=IST)) == "day_before"


def test_two_hour_reminder_skipped_if_window_passes_in_quiet_hours() -> None:
    t = _tenant()
    a = _appt(t, datetime(2027, 1, 5, 9, 0, tzinfo=IST))
    assert reminder_kind_due(a, t, datetime(2027, 1, 5, 7, 0, tzinfo=IST)) is None  # quiet
    assert reminder_kind_due(a, t, datetime(2027, 1, 5, 8, 0, tzinfo=IST)) is None  # too late


def test_customer_message_text() -> None:
    t = _tenant()
    items = due_reminders([(_appt(t, NOW + timedelta(hours=24)), t, None)], NOW)
    msg = build_customer_message(items[0])
    assert "Priya" in msg and "Haircut" in msg and "Glow Salon" in msg and "tomorrow" in msg


# ---- batch: channels & idempotency ------------------------------------------------


def test_batch_sends_whatsapp_and_is_idempotent() -> None:
    t = _tenant(whatsapp=True)
    a = _appt(t, NOW + timedelta(hours=2))
    db = _ReminderDB([(a, t, None)])
    wa = _FakeWA()

    res = asyncio.run(run_reminder_batch(db, settings=Settings(), now_utc=NOW, wa_client=wa))  # type: ignore[arg-type]
    assert res["whatsapp_sent"] == 1 and res["emailed_to_owner"] == 0
    assert wa.sent[0]["to_phone"] == "+919811122233"
    assert wa.sent[0]["phone_number_id"] == "PNID"
    assert a.reminder_2h_sent_at is not None

    res2 = asyncio.run(
        run_reminder_batch(db, settings=Settings(), now_utc=NOW + timedelta(minutes=15), wa_client=wa)  # type: ignore[arg-type]
    )
    assert res2["due"] == 0 and len(wa.sent) == 1


def test_batch_emails_owner_once_when_no_whatsapp() -> None:
    t = _tenant(whatsapp=False)
    a1 = _appt(t, NOW + timedelta(hours=24), customer_name="Priya")
    a2 = _appt(t, NOW + timedelta(hours=2), customer_name="Ravi", customer_phone="+919800000001")
    db = _ReminderDB([(a1, t, None), (a2, t, None)])
    captured: list[dict[str, Any]] = []

    res = asyncio.run(
        run_reminder_batch(
            db,  # type: ignore[arg-type]
            settings=_email_settings(),
            now_utc=NOW,
            wa_client=_FakeWA(),  # type: ignore[arg-type]
            http_client=_mock_resend(captured),
        )
    )
    assert res["emailed_to_owner"] == 2 and res["whatsapp_sent"] == 0
    assert len(captured) == 1  # one email for the tenant, not one per appointment
    body = captured[0]["text"]
    assert "Priya" in body and "Ravi" in body and "+919800000001" in body
    assert captured[0]["to"] == ["glow@salon.in"]
    assert a1.reminder_day_before_sent_at is not None and a2.reminder_2h_sent_at is not None


def test_batch_whatsapp_failure_falls_back_to_email() -> None:
    t = _tenant(whatsapp=True)
    a = _appt(t, NOW + timedelta(hours=24))
    captured: list[dict[str, Any]] = []
    res = asyncio.run(
        run_reminder_batch(
            _ReminderDB([(a, t, None)]),  # type: ignore[arg-type]
            settings=_email_settings(),
            now_utc=NOW,
            wa_client=_FakeWA(fail=True),  # type: ignore[arg-type]
            http_client=_mock_resend(captured),
        )
    )
    assert res["whatsapp_sent"] == 0 and res["emailed_to_owner"] == 1
    assert len(captured) == 1


def test_batch_unsent_when_email_fails_so_it_retries() -> None:
    t = _tenant(whatsapp=False)
    a = _appt(t, NOW + timedelta(hours=24))
    res = asyncio.run(
        run_reminder_batch(
            _ReminderDB([(a, t, None)]),  # type: ignore[arg-type]
            settings=_email_settings(),
            now_utc=NOW,
            http_client=_mock_resend([], status=500),
        )
    )
    assert res["failed"] == 1
    assert a.reminder_day_before_sent_at is None


# ---- endpoint ---------------------------------------------------------------------


def test_reminders_endpoint_requires_cron_secret() -> None:
    db = _ReminderDB([])
    app = create_app()

    async def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_settings] = lambda: Settings(cron_secret="s3cret")
    app.dependency_overrides[get_cron_whatsapp_client] = lambda: _FakeWA()
    client = TestClient(app)

    assert client.post("/api/cron/reminders").status_code == 401
    ok = client.post("/api/cron/reminders", headers={"X-Cron-Secret": "s3cret"})
    assert ok.status_code == 200
    assert ok.json()["status"] == "ok"
    assert db.commits == 1


def test_naive_utc_now_accepted() -> None:
    t = _tenant()
    now_naive = NOW.astimezone(UTC).replace(tzinfo=None)
    assert reminder_kind_due(_appt(t, NOW + timedelta(hours=24)), t, now_naive) == "day_before"
