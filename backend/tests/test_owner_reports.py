"""Owner digest + weekly ROI report batch (Pro only, WhatsApp first, email fallback)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from types import SimpleNamespace
from typing import Any

import pytest

from app.agents.digest_agent import (
    DailyDigestMetrics,
    WeeklyRoiMetrics,
    format_weekly_roi_report,
)
from app.core.config import Settings
from app.core.models import PlanStatus
from app.services import owner_reports
from app.services.whatsapp_v4 import WhatsAppAPIError


class _Scalars:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return self._rows


class _Result:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> _Scalars:
        return _Scalars(self._rows)


class _FakeDB:
    def __init__(self, tenants: list[Any]) -> None:
        self.tenants = tenants
        self.commits = 0

    async def execute(self, stmt: Any) -> _Result:
        return _Result(self.tenants)

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:  # pragma: no cover
        pass


class _FakeWA:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[dict[str, Any]] = []

    async def send_text_message(self, **kwargs: Any) -> str:
        if self.fail:
            raise WhatsAppAPIError(500, "boom")
        self.sent.append(kwargs)
        return "wamid.1"


def _tenant(tier: str = "pro", tz: str = "Asia/Kolkata", **over: Any) -> SimpleNamespace:
    base = dict(
        id=uuid.uuid4(),
        business_name="Smile Clinic",
        plan_tier=tier,
        plan_status=PlanStatus.ACTIVE,
        is_suspended=False,
        timezone=tz,
        owner_email="owner@example.com",
        owner_whatsapp_phone="+91 98200 12345",
        whatsapp_phone_id="123",
        whatsapp_access_token="enc",
        last_digest_on=None,
        last_roi_report_on=None,
    )
    base.update(over)
    return SimpleNamespace(**base)


@pytest.fixture(autouse=True)
def _patch(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    emails: list[Any] = []

    async def fake_daily(db: Any, tenant: Any, day: date) -> DailyDigestMetrics:
        return DailyDigestMetrics(tenant.business_name, "06 Dec", 3, 1, 0, 1500.0)

    async def fake_weekly(db: Any, tenant: Any, start: date) -> WeeklyRoiMetrics:
        return WeeklyRoiMetrics(tenant.business_name, "01 Dec – 07 Dec", 9, 4, 6000.0, 2, 2500.0, 1, 3)

    async def fake_email(email: Any, **_: Any) -> bool:
        emails.append(email)
        return True

    monkeypatch.setattr(owner_reports, "build_daily_metrics", fake_daily)
    monkeypatch.setattr(owner_reports, "build_weekly_metrics", fake_weekly)
    monkeypatch.setattr(owner_reports, "send_owner_email", fake_email)
    monkeypatch.setattr(owner_reports, "decrypt_token", lambda token, settings=None: "tok")
    return {"emails": emails}


# 2026-12-06 is a Sunday. 15:30 UTC == 21:00 IST; Monday 2026-12-07 03:30 UTC == 09:00 IST.
SUN_9PM_IST = datetime(2026, 12, 6, 15, 30, tzinfo=timezone.utc)
MON_9AM_IST = datetime(2026, 12, 7, 3, 30, tzinfo=timezone.utc)
SUN_NOON_IST = datetime(2026, 12, 6, 6, 30, tzinfo=timezone.utc)


async def _run(tenants: list[Any], now: datetime, wa: _FakeWA | None) -> dict[str, Any]:
    return await owner_reports.run_owner_reports_batch(
        _FakeDB(tenants), settings=Settings(), now_utc=now, wa_client=wa  # type: ignore[arg-type]
    )


async def test_digest_sent_at_9pm_local_only_and_not_twice() -> None:
    t = _tenant()
    wa = _FakeWA()
    assert (await _run([t], SUN_NOON_IST, wa))["digests_sent"] == 0
    assert (await _run([t], SUN_9PM_IST, wa))["digests_sent"] == 1
    assert t.last_digest_on == date(2026, 12, 6)
    assert (await _run([t], SUN_9PM_IST, wa))["digests_sent"] == 0
    assert len(wa.sent) == 1
    assert wa.sent[0]["to_phone"] == "919820012345"
    assert "Daily Digest" in wa.sent[0]["body"]


async def test_starter_tenant_skipped() -> None:
    wa = _FakeWA()
    res = await _run([_tenant(tier="starter")], SUN_9PM_IST, wa)
    assert res["digests_sent"] == 0 and wa.sent == []


async def test_whatsapp_failure_falls_back_to_email(_patch: dict[str, Any]) -> None:
    t = _tenant()
    res = await _run([t], SUN_9PM_IST, _FakeWA(fail=True))
    assert res["digests_sent"] == 1
    assert len(_patch["emails"]) == 1
    assert _patch["emails"][0].to == "owner@example.com"


async def test_no_whatsapp_config_uses_email(_patch: dict[str, Any]) -> None:
    t = _tenant(whatsapp_phone_id=None)
    res = await _run([t], SUN_9PM_IST, _FakeWA())
    assert res["digests_sent"] == 1 and len(_patch["emails"]) == 1


async def test_weekly_report_monday_9am_local() -> None:
    t = _tenant()
    wa = _FakeWA()
    res = await _run([t], MON_9AM_IST, wa)
    assert res["roi_reports_sent"] == 1 and res["digests_sent"] == 0
    assert t.last_roi_report_on == date(2026, 12, 7)
    assert "Weekly ROI Report" in wa.sent[0]["body"]
    assert (await _run([t], MON_9AM_IST, wa))["roi_reports_sent"] == 0


async def test_undeliverable_report_is_retried_later(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_email(email: Any, **_: Any) -> bool:
        return False

    monkeypatch.setattr(owner_reports, "send_owner_email", no_email)
    t = _tenant(whatsapp_phone_id=None)
    res = await _run([t], SUN_9PM_IST, None)
    assert res["failed"] == 1 and t.last_digest_on is None


def test_weekly_formatter_has_real_numbers_only() -> None:
    text = format_weekly_roi_report(
        WeeklyRoiMetrics("Smile Clinic", "01 Dec – 07 Dec", 9, 4, 6000.0, 2, 2500.0, 1, 3)
    )
    assert "₹6,000" in text and "₹2,500" in text and "Bookings won by the AI: 4" in text
