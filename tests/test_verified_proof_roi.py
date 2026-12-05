"""Playwright E2E verification for Task 6.1: Verified Price Proof UI & Revenue-Protected ROI Strip.

Starts the built Next.js server on 127.0.0.1:3011, intercepts same-origin /api/* calls
with realistic verified-citation & ROI fixtures, and verifies in headless Chromium:
1. /dashboard displays the Revenue-Protected ROI Strip (After-Hours Bookings Value,
   Price & Discount Guardrails Triggered, Verified Rate-Card Replies) and expands
   the clickable "Verified from Rate Card" source excerpt in the transcript.
2. /chat displays the clickable "Verified from Rate Card" badge on AI replies and
   expands the source excerpt drawer.
3. /b/smilecare-dental displays the clickable "Verified from Rate Card" badge and
   expands the grounded rate-card proof drawer with 0 console/page errors.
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
PORT = 3011
WEB_URL = f"http://127.0.0.1:{PORT}"

TENANT_ID = "11111111-1111-1111-1111-111111111111"
LEAD_ID = "22222222-2222-2222-2222-222222222222"
CHUNK_ID = "33333333-3333-3333-3333-333333333333"
MSG_ID = "44444444-4444-4444-4444-444444444444"

MOCK_CITATION = {
    "chunk_id": CHUNK_ID,
    "source_label": "Dental Rate Card 2026.pdf",
    "source_type": "pdf",
    "excerpt": "Teeth Scaling & Polishing: Rs. 1,500 (30 mins). Root Canal: Rs. 4,500.",
}

MOCK_TENANT = {
    "id": TENANT_ID,
    "business_name": "SmileCare Dental",
    "business_category": "clinic",
    "timezone": "Asia/Kolkata",
    "owner_name": "Dr. Ananya",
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
    "automation_mode": "autopilot",
    "billing_provider": "razorpay",
    "plan_tier": "starter",
    "plan_status": "active",
    "trial_ends_at": None,
    "created_at": "2026-11-20T10:00:00Z",
}

MOCK_OVERVIEW = {
    "tenant": MOCK_TENANT,
    "stats": {
        "total_leads": 4,
        "booked_leads": 2,
        "escalated_leads": 1,
        "qualifying_leads": 1,
        "cold_leads": 0,
        "total_messages": 10,
        "knowledge_chunks_count": 6,
        "confirmed_appointments": 3,
        "confirmed_bookings_value": 6500.0,
        "after_hours_bookings_count": 2,
        "after_hours_bookings_value": 5000.0,
        "bookings_currency": "INR",
        "price_guardrails_triggered": 2,
        "verified_replies_count": 5,
    },
}

MOCK_LEADS = [
    {
        "id": LEAD_ID,
        "customer_phone": "+919900011111",
        "customer_name": "Priya Sharma",
        "preferred_language": "en",
        "state": "BOOKED",
        "interested_service": "Teeth Scaling",
        "chaser_step": 0,
        "escalation_reason": None,
        "message_count": 2,
        "last_customer_msg_at": "2026-11-26T18:00:00Z",
        "last_outbound_msg_at": "2026-11-26T18:00:04Z",
        "created_at": "2026-11-26T18:00:00Z",
    }
]

MOCK_MESSAGES = [
    {
        "id": "44444444-4444-4444-4444-444444444440",
        "direction": "inbound",
        "content": "What is the price for teeth scaling?",
        "agent_name": None,
        "critic_verdict": None,
        "cited_sources": [],
        "created_at": "2026-11-26T18:00:00Z",
    },
    {
        "id": MSG_ID,
        "direction": "outbound",
        "content": "Teeth Scaling & Polishing is Rs. 1,500 (30 mins).",
        "agent_name": "2_rag",
        "critic_verdict": "approved",
        "cited_sources": [MOCK_CITATION],
        "created_at": "2026-11-26T18:00:04Z",
    },
]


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
            headers={"Access-Control-Allow-Origin": WEB_URL, "Access-Control-Allow-Credentials": "true"},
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
                    "Access-Control-Allow-Headers": "Content-Type, X-Visitor-Token",
                    "Access-Control-Allow-Methods": "GET, POST, PATCH, OPTIONS",
                },
            )
            return

        if url.endswith("/api/auth/me"):
            _fulfill_json(route, MOCK_TENANT)
        elif "/api/onboarding/tenants" in url:
            _fulfill_json(route, [MOCK_TENANT])
        elif f"/api/dashboard/{TENANT_ID}/overview" in url:
            _fulfill_json(route, MOCK_OVERVIEW)
        elif f"/api/dashboard/{TENANT_ID}/leads/{LEAD_ID}/messages" in url:
            _fulfill_json(route, MOCK_MESSAGES)
        elif f"/api/dashboard/{TENANT_ID}/leads" in url:
            _fulfill_json(route, MOCK_LEADS)
        elif f"/api/chat/{TENANT_ID}/history" in url:
            _fulfill_json(
                route,
                {
                    "tenant_id": TENANT_ID,
                    "lead_id": LEAD_ID,
                    "customer_phone": "+919800100001",
                    "customer_name": "Aarav Mehta",
                    "preferred_language": "en",
                    "lead_state": "QUALIFYING",
                    "interested_service": "Teeth Scaling",
                    "escalation_reason": None,
                    "automation_mode": "autopilot",
                    "proposed_slots": [],
                    "appointment": None,
                    "messages": MOCK_MESSAGES,
                },
            )
        elif "/api/public/smilecare-dental/session" in url:
            _fulfill_json(
                route,
                {
                    "visitor_token": "mock-visitor-token",
                    "token_type": "bearer",
                    "visitor_id": "vis_mock123",
                    "slug": "smilecare-dental",
                    "tenant_id": TENANT_ID,
                    "expires_in": 7200,
                },
            )
        elif "/api/public/smilecare-dental/history" in url:
            _fulfill_json(
                route,
                {
                    "slug": "smilecare-dental",
                    "visitor_id": "vis_mock123",
                    "customer_name": "Priya",
                    "preferred_language": "en",
                    "lead_state": "QUALIFYING",
                    "interested_service": "Teeth Scaling",
                    "proposed_slots": [],
                    "appointment": None,
                    "messages": [
                        {
                            "id": m["id"],
                            "direction": m["direction"],
                            "content": m["content"],
                            "cited_sources": m["cited_sources"],
                            "created_at": m["created_at"],
                        }
                        for m in MOCK_MESSAGES
                    ],
                },
            )
        elif "/api/public/smilecare-dental" in url:
            _fulfill_json(
                route,
                {
                    "slug": "smilecare-dental",
                    "business_name": "SmileCare Dental",
                    "business_category": "clinic",
                    "timezone": "Asia/Kolkata",
                    "working_hours": {"mon": ["10:00", "19:00"]},
                    "welcome_message": "Hi! Welcome to SmileCare Dental.",
                },
            )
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
            context = browser.new_context(viewport={"width": 1280, "height": 860})
            page = context.new_page()
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            install_api_mocks(page)

            # 1. Dashboard ROI Strip + Verified Price Proof
            page.goto(f"{WEB_URL}/dashboard", wait_until="networkidle")
            page.wait_for_selector('[data-testid="roi-strip"]', timeout=10000)
            after_hours = page.locator('[data-testid="roi-after-hours-count"]').inner_text()
            guardrails = page.locator('[data-testid="roi-guardrails-count"]').inner_text()
            verified_cnt = page.locator('[data-testid="roi-verified-replies"]').inner_text()
            assert after_hours.strip() == "2", f"Unexpected after-hours count: {after_hours}"
            assert guardrails.strip() == "2", f"Unexpected guardrails count: {guardrails}"
            assert verified_cnt.strip() == "5", f"Unexpected verified replies count: {verified_cnt}"

            proof_btn = page.locator('[data-testid="verified-price-proof-btn"]').first
            proof_btn.wait_for(state="visible", timeout=5000)
            proof_btn.click()
            drawer = page.locator('[data-testid="verified-price-proof-drawer"]').first
            drawer.wait_for(state="visible", timeout=5000)
            assert "Dental Rate Card 2026.pdf" in drawer.inner_text()
            assert "Rs. 1,500" in drawer.inner_text()
            print("[1/3] /dashboard ROI Strip & Verified Rate-Card Proof verified")

            # 2. /chat Verified Price Proof
            page.goto(f"{WEB_URL}/chat", wait_until="networkidle")
            chat_btn = page.locator('[data-testid="verified-price-proof-btn"]').first
            chat_btn.wait_for(state="visible", timeout=10000)
            chat_btn.click()
            chat_drawer = page.locator('[data-testid="verified-price-proof-drawer"]').first
            chat_drawer.wait_for(state="visible", timeout=5000)
            assert "Dental Rate Card 2026.pdf" in chat_drawer.inner_text()
            print("[2/3] /chat Verified Rate-Card Proof verified")

            # 3. /b/[slug] Verified Price Proof
            page.goto(f"{WEB_URL}/b/smilecare-dental", wait_until="networkidle")
            pub_btn = page.locator('[data-testid="verified-price-proof-btn"]').first
            pub_btn.wait_for(state="visible", timeout=10000)
            pub_btn.click()
            pub_drawer = page.locator('[data-testid="verified-price-proof-drawer"]').first
            pub_drawer.wait_for(state="visible", timeout=5000)
            assert "Dental Rate Card 2026.pdf" in pub_drawer.inner_text()
            assert "grounded rate-card proof" in pub_drawer.inner_text().lower()
            print("[3/3] /b/smilecare-dental Verified Rate-Card Proof verified")

            browser.close()

        assert not console_errors, f"Console errors detected: {console_errors}"
        assert not page_errors, f"Page errors detected: {page_errors}"
        print("ALL PLAYWRIGHT E2E CHECKS PASSED (0 console/page errors)")
        return 0
    finally:
        stop_server(proc)


if __name__ == "__main__":
    sys.exit(main())
