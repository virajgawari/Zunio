"""Playwright E2E for Task 7.1: vendor login / logout and protected pages.

Starts the built Next.js server on 127.0.0.1:3014 and mocks the same-origin /api/* calls
with a stateful fake session. Verifies in headless Chromium:
1. Anonymous /dashboard redirects to /login?next=/dashboard.
2. Wrong password shows an error; correct login returns to /dashboard, which loads
   and shows the business name in the top nav.
3. Log out goes to /login, and /dashboard redirects to /login again.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = REPO_ROOT / "web"
PORT = 3014
WEB_URL = f"http://127.0.0.1:{PORT}"

TENANT_ID = "11111111-1111-1111-1111-111111111111"
EMAIL = "ananya@smilecare.in"
PASSWORD = "correct-horse-1"

MOCK_TENANT = {
    "id": TENANT_ID,
    "business_name": "SmileCare Dental Clinic",
    "business_category": "clinic",
    "timezone": "Asia/Kolkata",
    "owner_name": "Dr. Ananya Rao",
    "owner_email": EMAIL,
    "owner_whatsapp_phone": "+919820012345",
    "public_slug": "smilecare-dental",
    "role": "vendor",
    "monthly_token_cap": 500000,
    "waba_id": None,
    "whatsapp_phone_id": None,
    "whatsapp_display_phone": None,
    "whatsapp_connected": False,
    "gcal_calendar_id": "primary",
    "gcal_connected": False,
    "working_hours": {"mon": ["10:00", "19:00"]},
    "service_intake_rules": [],
    "automation_mode": "autopilot",
    "billing_provider": "razorpay",
    "plan_tier": "starter",
    "plan_status": "active",
    "trial_ends_at": None,
    "created_at": "2026-11-27T10:00:00Z",
}

MOCK_OVERVIEW = {
    "tenant": MOCK_TENANT,
    "stats": {
        "total_leads": 0,
        "booked_leads": 0,
        "escalated_leads": 0,
        "qualifying_leads": 0,
        "cold_leads": 0,
        "total_messages": 0,
        "knowledge_chunks_count": 0,
        "confirmed_appointments": 0,
    },
}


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


def install_api_mocks(page, state: dict) -> None:
    def _json(route, data: object, status: int = 200) -> None:
        route.fulfill(status=status, content_type="application/json", body=json.dumps(data))

    def _unauthorized(route) -> None:
        _json(route, {"detail": "Not authenticated"}, status=401)

    def _handler(route) -> None:
        req = route.request
        url = req.url.split("?", 1)[0]
        method = req.method

        if url.endswith("/api/auth/login") and method == "POST":
            body = json.loads(req.post_data or "{}")
            state["login_attempts"] += 1
            if body.get("email") == EMAIL and body.get("password") == PASSWORD:
                state["logged_in"] = True
                _json(
                    route,
                    {
                        "access_token": "mock-jwt",
                        "token_type": "bearer",
                        "expires_in": 3600,
                        "tenant": MOCK_TENANT,
                    },
                )
            else:
                _json(route, {"detail": "Invalid email or password"}, status=401)
        elif url.endswith("/api/auth/logout") and method == "POST":
            state["logged_in"] = False
            state["logouts"] += 1
            _json(route, {"status": "logged_out"})
        elif not state["logged_in"]:
            _unauthorized(route)
        elif url.endswith("/api/auth/me"):
            _json(route, MOCK_TENANT)
        elif url.endswith("/api/onboarding/tenants"):
            _json(route, [MOCK_TENANT])
        elif url.endswith(f"/api/dashboard/{TENANT_ID}/overview"):
            _json(route, MOCK_OVERVIEW)
        elif f"/api/dashboard/{TENANT_ID}/leads" in url:
            _json(route, [])
        else:
            _json(route, {"detail": f"unmocked {method} {url}"}, status=404)

    page.route("**/api/**", _handler)



def stop_server(proc: subprocess.Popen) -> None:
    """Stop `npm run start` and its node child (terminate() alone orphans it on Windows)."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


def main() -> int:
    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    proc = subprocess.Popen(
        [npm_cmd, "run", "start", "--", "-p", str(PORT), "-H", "127.0.0.1"],
        cwd=str(WEB_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    console_errors: list[str] = []
    page_errors: list[str] = []
    state = {"logged_in": False, "login_attempts": 0, "logouts": 0}

    try:
        wait_for_web()
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 860})
            page = context.new_page()

            def _on_console(msg) -> None:
                # Expected 401s from the anonymous checks are logged by Chromium as resource errors.
                if msg.type == "error" and "401" not in msg.text:
                    console_errors.append(msg.text)

            page.on("console", _on_console)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            install_api_mocks(page, state)

            # 1. Anonymous /dashboard -> /login?next=/dashboard
            page.goto(f"{WEB_URL}/dashboard")
            page.wait_for_url("**/login?next=%2Fdashboard", timeout=10000)
            page.get_by_role("heading", name="Log in to your business").wait_for(timeout=5000)
            assert page.locator("header").count() == 0, "TopNav should be hidden on /login"
            print("[1/3] Anonymous /dashboard redirects to /login")

            # 2. Wrong password, then correct login -> back to /dashboard
            page.get_by_label("Owner email").fill(EMAIL)
            page.get_by_label("Password").fill("wrong-password")
            page.get_by_role("button", name="Log in").click()
            page.get_by_role("alert").filter(has_text="Wrong email or password").wait_for(
                timeout=5000
            )
            assert not state["logged_in"]

            page.get_by_label("Password").fill(PASSWORD)
            page.get_by_role("button", name="Log in").click()
            page.wait_for_url(f"{WEB_URL}/dashboard", timeout=10000)
            page.locator('[data-testid="session-business"]').filter(
                has_text="SmileCare Dental Clinic"
            ).wait_for(timeout=10000)
            assert state["login_attempts"] == 2
            print("[2/3] Login lands on /dashboard with the business name in the nav")

            # 3. Log out -> /login; /dashboard redirects again
            page.get_by_role("button", name="Log out").click()
            page.wait_for_url("**/login", timeout=10000)
            assert state["logouts"] == 1 and not state["logged_in"]
            page.goto(f"{WEB_URL}/dashboard")
            page.wait_for_url("**/login?next=%2Fdashboard", timeout=10000)
            print("[3/3] Logout returns to /login and /dashboard is protected again")

            browser.close()

        assert not console_errors, f"Console errors: {console_errors}"
        assert not page_errors, f"Page errors: {page_errors}"
        print("PLAYWRIGHT E2E PASSED: vendor login / logout (0 unexpected console/page errors)")
        return 0
    finally:
        stop_server(proc)


if __name__ == "__main__":
    sys.exit(main())
