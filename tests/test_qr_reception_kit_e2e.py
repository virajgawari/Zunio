"""Playwright E2E & visual verification for Task 6.3: Instant Printable QR Reception Kit & Bio Link."""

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
PORT = 3013
WEB_URL = f"http://127.0.0.1:{PORT}"

TENANT_ID = "11111111-1111-1111-1111-111111111111"

MOCK_TENANT = {
    "id": TENANT_ID,
    "business_name": "SmileCare Dental Clinic",
    "business_category": "clinic",
    "timezone": "Asia/Kolkata",
    "owner_name": "Dr. Ananya Rao",
    "owner_email": "ananya@smilecare.in",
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
        "total_leads": 3,
        "booked_leads": 2,
        "escalated_leads": 0,
        "qualifying_leads": 1,
        "cold_leads": 0,
        "total_messages": 8,
        "knowledge_chunks_count": 4,
        "confirmed_appointments": 2,
        "confirmed_bookings_value": 4500.0,
        "after_hours_bookings_count": 1,
        "after_hours_bookings_value": 1500.0,
        "bookings_currency": "INR",
        "price_guardrails_triggered": 1,
        "verified_replies_count": 4,
    },
}


def wait_for_web(timeout_s: float = 25.0) -> None:
    deadline = time.time() + timeout_s
    last_err = None
    while time.time() < deadline:
        try:
            r = httpx.get(f"{WEB_URL}/dashboard", timeout=3.0)
            if r.status_code == 200:
                return
        except Exception as exc:
            last_err = exc
        time.sleep(0.4)
    raise RuntimeError(f"Next.js server did not start within {timeout_s}s: {last_err}")


def install_api_mocks(page) -> None:
    def _fulfill_json(route, data: object, status: int = 200) -> None:
        route.fulfill(
            status=status,
            content_type="application/json",
            headers={
                "Access-Control-Allow-Origin": WEB_URL,
                "Access-Control-Allow-Credentials": "true",
            },
            body=json.dumps(data),
        )

    def _handler(route) -> None:
        url = route.request.url
        if route.request.method == "OPTIONS":
            route.fulfill(
                status=204,
                headers={
                    "Access-Control-Allow-Origin": WEB_URL,
                    "Access-Control-Allow-Credentials": "true",
                    "Access-Control-Allow-Headers": "Content-Type",
                    "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, OPTIONS",
                },
            )
            return

        if url.endswith("/api/auth/me"):
            _fulfill_json(route, MOCK_TENANT)
        elif url.endswith(f"/api/onboarding/tenants/{TENANT_ID}/intake-rules"):
            _fulfill_json(route, {"tenant_id": TENANT_ID, "rules": []})
        elif f"/api/onboarding/tenants/{TENANT_ID}/knowledge" in url:
            _fulfill_json(route, [])
        elif "/api/onboarding/tenants" in url:
            _fulfill_json(route, [MOCK_TENANT])
        elif f"/api/dashboard/{TENANT_ID}/overview" in url:
            _fulfill_json(route, MOCK_OVERVIEW)
        elif f"/api/dashboard/{TENANT_ID}/leads" in url:
            _fulfill_json(route, [])
        else:
            route.continue_()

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

    try:
        wait_for_web()
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 900})
            page = context.new_page()
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            install_api_mocks(page)

            # 1. Verify QR Reception Kit in /dashboard
            page.goto(f"{WEB_URL}/dashboard", wait_until="networkidle")
            toggle_btn = page.locator('[data-testid="toggle-qr-kit-btn"]')
            toggle_btn.wait_for(state="visible", timeout=10000)
            toggle_btn.click()

            kit = page.locator('[data-testid="qr-reception-kit"]')
            kit.wait_for(state="visible", timeout=5000)
            svg = page.locator('[data-testid="qr-code-svg"]')
            svg.wait_for(state="visible", timeout=5000)
            svg_box = svg.bounding_box()
            assert svg_box and svg_box["width"] >= 120 and svg_box["height"] >= 120, (
                f"Unexpected QR SVG dimensions: {svg_box}"
            )
            path_d = svg.locator("path").get_attribute("d") or ""
            assert len(path_d) > 200, "QR SVG path appears empty or invalid"

            bio_val = page.locator('[data-testid="qr-bio-link-input"]').input_value()
            widget_val = page.locator('[data-testid="qr-widget-snippet-input"]').input_value()
            assert bio_val.endswith("/b/smilecare-dental"), f"Unexpected bio URL: {bio_val}"
            assert 'data-business="smilecare-dental"' in widget_val, (
                f"Unexpected widget snippet: {widget_val}"
            )
            assert "/widget.js" in widget_val

            page.locator('[data-testid="copy-bio-link-btn"]').click()
            page.get_by_role("button", name="Copied!").wait_for(timeout=3000)
            print("[1/2] /dashboard QR Reception Kit, SVG QR & Copy Link verified")

            # 2. Verify QR Reception Kit in /onboarding Step 2
            page.goto(f"{WEB_URL}/onboarding", wait_until="networkidle")
            page.locator('[data-testid="qr-standee-card"]').wait_for(
                state="visible", timeout=8000
            )
            assert "SmileCare Dental Clinic" in page.locator('[data-testid="qr-standee-card"]').inner_text()
            print("[2/2] /onboarding Step 2 QR Reception Kit standee verified")

            browser.close()

        assert not console_errors, f"Console errors: {console_errors}"
        assert not page_errors, f"Page errors: {page_errors}"
        print("ALL QR RECEPTION KIT PLAYWRIGHT CHECKS PASSED (0 console/page errors)")
        return 0
    finally:
        stop_server(proc)


if __name__ == "__main__":
    sys.exit(main())
