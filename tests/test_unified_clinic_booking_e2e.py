"""Playwright E2E for Unified Clinic Booking:
1. /desk unauthenticated guard -> redirects to /login?next=%2Fdesk.
2. /desk Receptionist Mobile PWA Desk (390x844):
   - Loads queue snapshot with pending approval, serving token, and waiting tokens.
   - Approves pending request -> assigns token #, renders WhatsApp alert + wa.me link.
   - Adds walk-in patient -> appears in waiting queue.
   - Clicks "Next Patient" -> advances Now Serving and renders 3-away / 1-away alerts.
3. /q/sunrise-clinic Public Live Queue Tracker (390x844):
   - Displays business name, session label, Now Serving #, and waiting count.
   - Submits self-check-in request -> shows Pending Reception Approval + clinic wa.me link.
4. /dashboard Appointments Day Calendar & /desk link:
   - Authenticated /dashboard renders /desk link.
   - Appointments tab loads Day Calendar view with a pending_approval booking.
   - Clicks Approve -> confirms booking and removes Pending Approval badge.

Requires a production build (`npm run build` in web/).
Run: python tests/test_unified_clinic_booking_e2e.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = REPO_ROOT / "web"
PORT = 3017
WEB_URL = f"http://127.0.0.1:{PORT}"

TENANT_ID = "11111111-1111-1111-1111-111111111111"
SLUG = "sunrise-clinic"
TODAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")

MOCK_TENANT = {
    "id": TENANT_ID,
    "business_name": "Sunrise Dental & Health Clinic",
    "business_category": "clinic",
    "timezone": "Asia/Kolkata",
    "owner_name": "Dr. Meera Iyer",
    "owner_email": "meera@sunriseclinic.in",
    "owner_whatsapp_phone": "+919820012345",
    "public_slug": SLUG,
    "role": "vendor",
    "monthly_token_cap": 500000,
    "waba_id": None,
    "whatsapp_phone_id": None,
    "whatsapp_display_phone": None,
    "whatsapp_connected": False,
    "gcal_calendar_id": "primary",
    "gcal_connected": False,
    "working_hours": {"mon": ["09:00", "18:00"], "tue": ["09:00", "18:00"]},
    "service_intake_rules": [],
    "automation_mode": "autopilot",
    "billing_provider": "razorpay",
    "plan_tier": "starter",
    "plan_status": "active",
    "trial_ends_at": None,
    "created_at": "2026-12-01T10:00:00Z",
}

MOCK_OVERVIEW = {
    "tenant": MOCK_TENANT,
    "stats": {
        "total_leads": 3,
        "booked_leads": 2,
        "escalated_leads": 0,
        "qualifying_leads": 1,
        "cold_leads": 0,
        "total_messages": 10,
        "knowledge_chunks_count": 4,
        "confirmed_appointments": 1,
        "after_hours_bookings": 1,
        "guardrails_triggered": 0,
        "verified_replies": 6,
        "reminders_sent": 1,
    },
}

SESSIONS = [
    {"key": "morning", "label": "Morning OPD", "start": "09:00", "end": "13:00", "max_tokens": 40},
    {"key": "evening", "label": "Evening OPD", "start": "17:00", "end": "21:00", "max_tokens": 40},
]


def wait_for_web(timeout_s: float = 25.0) -> None:
    deadline = time.time() + timeout_s
    last_err = None
    while time.time() < deadline:
        try:
            r = httpx.get(f"{WEB_URL}/login", timeout=3.0)
            if r.status_code == 200:
                return
        except Exception as exc:
            last_err = exc
        time.sleep(0.4)
    raise RuntimeError(f"Next.js server did not start within {timeout_s}s: {last_err}")


def make_initial_state() -> dict:
    return {
        "authenticated": False,
        "calls": [],
        "next_token_num": 5,
        "now_serving": {
            "id": "tok-1",
            "queue_date": TODAY,
            "session_key": "morning",
            "token_number": 1,
            "status": "called",
            "source": "walkin",
            "customer_name": "Ramesh Kumar",
            "customer_phone": "+919820000001",
            "notes": None,
            "created_at": "2026-12-07T09:00:00Z",
        },
        "waiting": [
            {
                "id": "tok-2",
                "queue_date": TODAY,
                "session_key": "morning",
                "token_number": 2,
                "status": "waiting",
                "source": "whatsapp",
                "customer_name": "Sita Verma",
                "customer_phone": "+919820000002",
                "notes": None,
                "created_at": "2026-12-07T09:05:00Z",
            },
            {
                "id": "tok-3",
                "queue_date": TODAY,
                "session_key": "morning",
                "token_number": 3,
                "status": "waiting",
                "source": "web",
                "customer_name": "Arjun Nair",
                "customer_phone": "+919820000003",
                "notes": None,
                "created_at": "2026-12-07T09:10:00Z",
            },
            {
                "id": "tok-4",
                "queue_date": TODAY,
                "session_key": "morning",
                "token_number": 4,
                "status": "waiting",
                "source": "web",
                "customer_name": "Priya Singh",
                "customer_phone": "+919820000004",
                "notes": None,
                "created_at": "2026-12-07T09:15:00Z",
            },
        ],
        "pending": [
            {
                "id": "tok-p1",
                "queue_date": TODAY,
                "session_key": "morning",
                "token_number": None,
                "status": "pending_approval",
                "source": "whatsapp",
                "customer_name": "Asha Patel",
                "customer_phone": "+919820077777",
                "notes": "Morning fever check",
                "created_at": "2026-12-07T09:20:00Z",
            }
        ],
        "served_count": 0,
        "skipped_count": 0,
        "public_my_token": None,
        "appointments": [
            {
                "id": "appt-pending-1",
                "kind": "booking",
                "source": "ai",
                "status": "pending_approval",
                "service_name": "Dental Consultation",
                "start_time": f"{TODAY}T11:00:00+05:30",
                "end_time": f"{TODAY}T11:30:00+05:30",
                "customer_name": "Vikram Joshi",
                "customer_phone": "+919820099999",
                "lead_id": "lead-1",
                "notes": "First visit",
                "quoted_price": 500,
                "currency": "INR",
            }
        ],
    }


def snapshot_from(state: dict) -> dict:
    return {
        "tenant_id": TENANT_ID,
        "business_name": MOCK_TENANT["business_name"],
        "public_slug": SLUG,
        "booking_mode": "token_queue",
        "queue_date": TODAY,
        "session_key": "morning",
        "session_label": "Morning OPD",
        "sessions": SESSIONS,
        "avg_token_minutes": 10,
        "queue_paused": False,
        "whatsapp_connected": False,
        "now_serving": state["now_serving"],
        "waiting": state["waiting"],
        "pending": state["pending"],
        "served_count": state["served_count"],
        "skipped_count": state["skipped_count"],
    }


def install_api_mocks(page, state: dict) -> None:
    def _json(route, data: object, status: int = 200) -> None:
        route.fulfill(status=status, content_type="application/json", body=json.dumps(data))

    def _handler(route) -> None:
        req = route.request
        url = req.url.split("?", 1)[0]
        method = req.method
        state["calls"].append(f"{method} {url}")

        # Public queue endpoints (no auth required)
        if url.endswith(f"/api/public/{SLUG}/queue") and method == "GET":
            _json(
                route,
                {
                    "business_name": MOCK_TENANT["business_name"],
                    "public_slug": SLUG,
                    "booking_mode": "token_queue",
                    "queue_date": TODAY,
                    "session_key": "morning",
                    "session_label": "Morning OPD",
                    "sessions": SESSIONS,
                    "now_serving_number": state["now_serving"]["token_number"] if state["now_serving"] else None,
                    "waiting_count": len(state["waiting"]),
                    "est_wait_minutes": len(state["waiting"]) * 10,
                    "avg_token_minutes": 10,
                    "queue_paused": False,
                    "my_token": state["public_my_token"],
                },
            )
            return

        if url.endswith(f"/api/public/{SLUG}/queue/request") and method == "POST":
            body = json.loads(req.post_data or "{}")
            tok_id = "tok-pub-1"
            state["public_my_token"] = {
                "id": tok_id,
                "status": "pending_approval",
                "token_number": None,
                "session_key": "morning",
                "people_ahead": None,
                "est_wait_minutes": None,
            }
            _json(
                route,
                {
                    "token_id": tok_id,
                    "status": "pending_approval",
                    "session_key": "morning",
                    "session_label": "Morning OPD",
                    "queue_date": TODAY,
                    "clinic_wa_me_url": f"https://wa.me/919820012345?text=Hi+{body.get('customer_name', '')}",
                },
            )
            return

        # Auth gate for protected routes
        if url.endswith("/api/auth/me") and method == "GET":
            if not state["authenticated"]:
                _json(route, {"detail": "Not authenticated"}, status=401)
                return
            _json(route, {"tenant": MOCK_TENANT, "role": "vendor"})
            return

        if not state["authenticated"]:
            _json(route, {"detail": "Not authenticated"}, status=401)
            return

        # Tenant + Dashboard endpoints
        if url.endswith("/api/onboarding/tenants") and method == "GET":
            _json(route, [MOCK_TENANT])
            return

        if url.endswith(f"/api/dashboard/{TENANT_ID}/overview") and method == "GET":
            _json(route, MOCK_OVERVIEW)
            return

        if url.endswith(f"/api/dashboard/{TENANT_ID}/leads") and method == "GET":
            _json(route, [])
            return

        # Desk endpoints
        if url.endswith(f"/api/desk/{TENANT_ID}/queue") and method == "GET":
            _json(route, snapshot_from(state))
            return

        if f"/api/desk/{TENANT_ID}/tokens/" in url and url.endswith("/approve") and method == "POST":
            tok_id = url.split("/")[-2]
            approved_tok = None
            remaining_pending = []
            for p in state["pending"]:
                if p["id"] == tok_id:
                    num = state["next_token_num"]
                    state["next_token_num"] += 1
                    approved_tok = {**p, "status": "waiting", "token_number": num}
                else:
                    remaining_pending.append(p)
            state["pending"] = remaining_pending
            if approved_tok:
                state["waiting"].append(approved_tok)
            alert = {
                "token_id": tok_id,
                "token_number": approved_tok["token_number"] if approved_tok else 5,
                "customer_name": approved_tok["customer_name"] if approved_tok else "Patient",
                "customer_phone": approved_tok["customer_phone"] if approved_tok else "+919820077777",
                "alert_type": "approved",
                "people_ahead": len(state["waiting"]) - 1,
                "message_text": "Your token is confirmed!",
                "wa_me_url": "https://wa.me/919820077777?text=Token+confirmed",
                "sent_via_cloud_api": False,
            }
            _json(route, {"token": approved_tok, "alert": alert})
            return

        if url.endswith(f"/api/desk/{TENANT_ID}/tokens/walkin") and method == "POST":
            body = json.loads(req.post_data or "{}")
            num = state["next_token_num"]
            state["next_token_num"] += 1
            walkin_tok = {
                "id": f"tok-w{num}",
                "queue_date": TODAY,
                "session_key": "morning",
                "token_number": num,
                "status": "waiting",
                "source": "walkin",
                "customer_name": body.get("customer_name", "Walk-in"),
                "customer_phone": body.get("customer_phone", "9820011111"),
                "notes": body.get("notes"),
                "created_at": "2026-12-07T09:25:00Z",
            }
            state["waiting"].append(walkin_tok)
            _json(route, {"token": walkin_tok, "wa_me_url": "https://wa.me/919820011111"})
            return

        if url.endswith(f"/api/desk/{TENANT_ID}/queue/next") and method == "POST":
            if state["now_serving"]:
                state["served_count"] += 1
            next_tok = state["waiting"].pop(0) if state["waiting"] else None
            if next_tok:
                next_tok = {**next_tok, "status": "called"}
            state["now_serving"] = next_tok
            alerts = []
            if len(state["waiting"]) >= 1:
                w0 = state["waiting"][0]
                alerts.append(
                    {
                        "token_id": w0["id"],
                        "token_number": w0["token_number"],
                        "customer_name": w0["customer_name"],
                        "customer_phone": w0["customer_phone"],
                        "alert_type": "one_away",
                        "people_ahead": 1,
                        "message_text": "You are next!",
                        "wa_me_url": f"https://wa.me/{w0['customer_phone'].lstrip('+')}?text=Next",
                        "sent_via_cloud_api": False,
                    }
                )
            if len(state["waiting"]) >= 3:
                w2 = state["waiting"][2]
                alerts.append(
                    {
                        "token_id": w2["id"],
                        "token_number": w2["token_number"],
                        "customer_name": w2["customer_name"],
                        "customer_phone": w2["customer_phone"],
                        "alert_type": "three_away",
                        "people_ahead": 3,
                        "message_text": "3 patients ahead of you.",
                        "wa_me_url": f"https://wa.me/{w2['customer_phone'].lstrip('+')}?text=3+ahead",
                        "sent_via_cloud_api": False,
                    }
                )
            _json(route, {"snapshot": snapshot_from(state), "alerts": alerts})
            return

        # Appointments + Day Calendar endpoints
        if url.endswith(f"/api/dashboard/{TENANT_ID}/appointments/day") and method == "GET":
            _json(
                route,
                {
                    "timezone": "Asia/Kolkata",
                    "date": TODAY,
                    "working_window": ["09:00", "18:00"],
                    "capacity": 1,
                    "appointments": state["appointments"],
                    "open_slots": [
                        {"start_iso": f"{TODAY}T10:00:00+05:30", "end_iso": f"{TODAY}T10:30:00+05:30"},
                        {"start_iso": f"{TODAY}T12:00:00+05:30", "end_iso": f"{TODAY}T12:30:00+05:30"},
                    ],
                },
            )
            return

        if url.endswith(f"/api/dashboard/{TENANT_ID}/appointments") and method == "GET":
            _json(route, {"timezone": "Asia/Kolkata", "items": state["appointments"]})
            return

        if f"/api/dashboard/{TENANT_ID}/appointments/" in url and url.endswith("/approve") and method == "POST":
            appt_id = url.split("/")[-2]
            updated = None
            for idx, item in enumerate(state["appointments"]):
                if item["id"] == appt_id:
                    updated = {**item, "status": "confirmed"}
                    state["appointments"][idx] = updated
                    break
            _json(route, updated or {})
            return

        _json(route, {})

    page.route("**/api/**", _handler)


def main() -> int:
    env = {**os.environ, "PORT": str(PORT), "HOSTNAME": "127.0.0.1"}
    npx_cmd = "npx.cmd" if os.name == "nt" else "npx"
    proc = subprocess.Popen(
        [npx_cmd, "next", "start", "-H", "127.0.0.1", "-p", str(PORT)],
        cwd=str(WEB_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    console_errors: list[str] = []
    page_errors: list[str] = []

    try:
        wait_for_web()
        state = make_initial_state()

        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(viewport={"width": 390, "height": 844})
            page = context.new_page()
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            install_api_mocks(page, state)

            # 1. /desk unauthenticated guard
            page.goto(f"{WEB_URL}/desk")
            page.wait_for_url("**/login?next=%2Fdesk", timeout=10000)

            # 2. /desk Receptionist Mobile PWA Desk (390x844)
            state["authenticated"] = True
            page.goto(f"{WEB_URL}/desk")
            expect(page.get_by_text("Sunrise Dental & Health Clinic")).to_be_visible()
            expect(page.get_by_text("#1")).to_be_visible()
            expect(page.get_by_text("Pending Approvals (1)")).to_be_visible()
            expect(page.get_by_text("Asha Patel")).to_be_visible()

            # Approve pending request
            page.get_by_role("button", name="Approve").click()
            expect(page.get_by_text("Pending Approvals (0)")).to_be_visible()
            expect(page.get_by_text("WhatsApp Patient Alerts")).to_be_visible()
            expect(page.get_by_role("link", name="Send on WhatsApp ↗").first).to_be_visible()

            # Add walk-in patient
            page.get_by_role("button", name="+ Walk-in").click()
            page.get_by_placeholder("Patient name").fill("Kiran Rao")
            page.get_by_placeholder("10-digit mobile").fill("9820066666")
            page.get_by_role("button", name="Issue Token").click()
            expect(page.get_by_text("Kiran Rao")).to_be_visible()

            # Call Next Patient -> Now Serving advances from #1 to #2 Sita Verma
            page.get_by_role("button", name="Next Patient →").click()
            expect(page.get_by_text("#2").first).to_be_visible()
            expect(page.get_by_text("Sita Verma").first).to_be_visible()
            expect(page.get_by_text("1 ahead").first).to_be_visible()
            expect(page.get_by_text("3 ahead").first).to_be_visible()

            # 3. /q/sunrise-clinic Public Live Queue Tracker (390x844)
            page.goto(f"{WEB_URL}/q/{SLUG}")
            expect(page.get_by_text("Live Clinic Queue")).to_be_visible()
            expect(page.get_by_text("Sunrise Dental & Health Clinic")).to_be_visible()
            expect(page.get_by_text("#2")).to_be_visible()

            page.get_by_placeholder("Your full name").fill("Neha Gupta")
            page.get_by_placeholder("10-digit WhatsApp / mobile number").fill("9820088888")
            page.get_by_placeholder("Reason / visit note (optional)").fill("Routine checkup")
            page.get_by_role("button", name="Request Token").click()

            expect(page.get_by_text("Pending Reception Approval")).to_be_visible()
            expect(page.get_by_role("link", name="Confirm on Clinic WhatsApp ↗")).to_be_visible()

            # 4. /dashboard Appointments Day Calendar & /desk link (desktop viewport)
            page.set_viewport_size({"width": 1280, "height": 800})
            page.goto(f"{WEB_URL}/dashboard")
            expect(page.locator('a[href="/desk"]').first).to_be_visible()

            page.get_by_role("tab", name="Appointments").click()
            expect(page.get_by_test_id("appointments-panel")).to_be_visible()
            expect(page.get_by_role("button", name="Day Calendar")).to_be_visible()
            expect(page.get_by_text("Vikram Joshi")).to_be_visible()
            expect(page.get_by_text("Pending Approval")).to_be_visible()

            page.get_by_role("button", name="Approve").click()
            expect(page.get_by_text("Pending Approval")).to_have_count(0)
            assert any(f"/api/dashboard/{TENANT_ID}/appointments/appt-pending-1/approve" in c for c in state["calls"])

            browser.close()

        # Filter out expected 401 console log from the intentional unauthenticated /desk check
        unexpected_console = [e for e in console_errors if "401" not in e]
        assert not unexpected_console, f"Unexpected console errors: {unexpected_console}"
        assert not page_errors, f"Uncaught page errors: {page_errors}"
        print("OK: Unified Clinic Booking Playwright E2E passed (0 page errors, 0 unexpected console errors)")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())
