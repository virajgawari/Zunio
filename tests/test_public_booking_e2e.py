"""Playwright E2E for Task 7.2: name + mobile capture before a public booking, with mocked API.

Requires a production build (`npm run build` in web/). Run: python tests/test_public_booking_e2e.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = REPO_ROOT / "web"
PORT = 3014
WEB_URL = f"http://127.0.0.1:{PORT}"
SLUG = "glow-salon"

SLOTS = [
    {"start_iso": "2026-12-10T10:00:00+05:30", "end_iso": "2026-12-10T10:30:00+05:30"},
    {"start_iso": "2026-12-10T11:00:00+05:30", "end_iso": "2026-12-10T11:30:00+05:30"},
]

PROFILE = {
    "slug": SLUG,
    "business_name": "Glow Salon",
    "business_category": "salon",
    "timezone": "Asia/Kolkata",
    "working_hours": {"mon": ["10:00", "19:00"]},
    "welcome_message": "Hi! Ask me about prices or book a slot.",
}

SESSION = {
    "visitor_token": "visitor-token",
    "token_type": "bearer",
    "visitor_id": "web_visitor1",
    "slug": SLUG,
    "tenant_id": "11111111-1111-1111-1111-111111111111",
    "expires_in": 86400,
}

PRIOR_MESSAGES = [
    {
        "id": "m1",
        "direction": "inbound",
        "content": "I want a haircut tomorrow",
        "cited_sources": [],
        "created_at": "2026-12-09T09:00:00Z",
    },
    {
        "id": "m2",
        "direction": "outbound",
        "content": "Here are the open slots for a Haircut.",
        "cited_sources": [],
        "created_at": "2026-12-09T09:00:02Z",
    },
]

HISTORY = {
    "slug": SLUG,
    "visitor_id": "web_visitor1",
    "customer_name": None,
    "contact_phone": None,
    "owner_notified": False,
    "preferred_language": "en",
    "lead_state": "SLOT_PROPOSED",
    "interested_service": "Haircut",
    "proposed_slots": SLOTS,
    "appointment": None,
    "messages": PRIOR_MESSAGES,
}


def _booked_response(name: str) -> dict:
    return {
        "slug": SLUG,
        "visitor_id": "web_visitor1",
        "customer_name": name,
        "contact_phone": "+919820012345",
        "needs_contact": False,
        "owner_notified": True,
        "preferred_language": "en",
        "status": "replied",
        "reply_text": "You're booked for a Haircut at 10:00 AM.",
        "lead_state": "BOOKED",
        "interested_service": "Haircut",
        "proposed_slots": [],
        "appointment": {
            "id": "a1",
            "service_name": "Haircut",
            "start_time": SLOTS[0]["start_iso"],
            "end_time": SLOTS[0]["end_iso"],
            "status": "confirmed",
            "quoted_price": 500,
            "currency": "INR",
        },
        "cited_sources": [],
        "messages": [
            *PRIOR_MESSAGES,
            {
                "id": "m3",
                "direction": "inbound",
                "content": "Please book option 1",
                "cited_sources": [],
                "created_at": "2026-12-09T09:01:00Z",
            },
            {
                "id": "m4",
                "direction": "outbound",
                "content": "You're booked for a Haircut at 10:00 AM.",
                "cited_sources": [],
                "created_at": "2026-12-09T09:01:02Z",
            },
        ],
    }


def wait_for_web(timeout_s: float = 25.0) -> None:
    deadline = time.time() + timeout_s
    last_err = None
    while time.time() < deadline:
        try:
            r = httpx.get(f"{WEB_URL}/b/{SLUG}", timeout=3.0)
            if r.status_code == 200:
                return
        except Exception as exc:
            last_err = exc
        time.sleep(0.4)
    raise RuntimeError(f"Next.js server did not start within {timeout_s}s: {last_err}")


def install_api_mocks(page, sent_payloads: list[dict]) -> None:
    cors = {
        "Access-Control-Allow-Origin": WEB_URL,
        "Access-Control-Allow-Credentials": "true",
    }

    def _json(route, data: object, status: int = 200) -> None:
        route.fulfill(
            status=status, content_type="application/json", headers=cors, body=json.dumps(data)
        )

    def _handler(route) -> None:
        req = route.request
        url = req.url.split("?")[0]
        if req.method == "OPTIONS":
            route.fulfill(
                status=204,
                headers={
                    **cors,
                    "Access-Control-Allow-Headers": "Content-Type, X-Visitor-Token",
                    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                },
            )
            return
        if url.endswith(f"/api/public/{SLUG}/session"):
            _json(route, SESSION)
        elif url.endswith(f"/api/public/{SLUG}/history"):
            _json(route, HISTORY)
        elif url.endswith(f"/api/public/{SLUG}/messages"):
            body = json.loads(req.post_data or "{}")
            sent_payloads.append(body)
            _json(route, _booked_response(body.get("customer_name") or ""))
        elif url.endswith(f"/api/public/{SLUG}"):
            _json(route, PROFILE)
        else:
            route.continue_()

    page.route("**/api/**", _handler)


def stop_server(proc: subprocess.Popen) -> None:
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
    sent_payloads: list[dict] = []

    try:
        wait_for_web()
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_context(
                viewport={"width": 420, "height": 860}, timezone_id="Asia/Kolkata", locale="en-US"
            ).new_page()
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            install_api_mocks(page, sent_payloads)

            page.goto(f"{WEB_URL}/b/{SLUG}", wait_until="networkidle")
            form = page.locator('[data-testid="contact-form"]')
            form.wait_for(state="visible", timeout=10000)

            slot_btn = page.get_by_role("button", name="10:00", exact=False).first
            expect(slot_btn).to_be_disabled()
            print("[1/4] Contact form shown; slots disabled until contact is entered")

            page.locator('[data-testid="contact-name"]').fill("Asha")
            page.locator('[data-testid="contact-phone"]').fill("12345")
            expect(page.get_by_text("Enter a valid mobile number.")).to_be_visible()
            expect(slot_btn).to_be_disabled()
            print("[2/4] Invalid mobile shows inline error and keeps slots disabled")

            page.locator('[data-testid="contact-phone"]').fill("98200 12345")
            expect(page.get_by_text("Enter a valid mobile number.")).to_have_count(0)
            expect(slot_btn).to_be_enabled()
            slot_btn.click()

            card = page.locator('[data-testid="appointment-contact-phone"]')
            card.wait_for(state="visible", timeout=8000)
            assert "+919820012345" in card.inner_text()
            assert page.get_by_text("Appointment Confirmed — Haircut").is_visible()
            print("[3/4] Booking confirmed; appointment card shows the contact phone")

            assert len(sent_payloads) == 1, sent_payloads
            assert sent_payloads[0].get("customer_name") == "Asha"
            assert sent_payloads[0].get("customer_phone") == "98200 12345"
            expect(form).to_have_count(0)
            print("[4/4] Request carried customer_name + customer_phone; form hidden after booking")

            browser.close()

        assert not console_errors, f"Console errors: {console_errors}"
        assert not page_errors, f"Page errors: {page_errors}"
        print("ALL PUBLIC BOOKING CONTACT-CAPTURE PLAYWRIGHT CHECKS PASSED")
        return 0
    finally:
        stop_server(proc)


if __name__ == "__main__":
    sys.exit(main())
