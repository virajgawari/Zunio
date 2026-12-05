"""End-to-end Playwright UI & Website Chat flow verification script.

Starts FastAPI (port 8000) and Next.js (port 3000) in the same process tree,
exercises Onboarding -> Website Chat (RAG + Local Booking + Escalation) ->
Vendor Dashboard -> Founder Admin, and asserts zero console/page errors.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT / "backend"
WEB_DIR = ROOT / "web"


def _wait_for_url(url: str, timeout_s: float = 40.0) -> None:
    deadline = time.time() + timeout_s
    last_err: Exception | None = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as resp:
                if resp.status < 500:
                    return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        time.sleep(0.5)
    raise RuntimeError(f"Timed out waiting for {url}: {last_err}")


def _is_listening(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=1.5) as resp:
            return resp.status < 500
    except Exception:  # noqa: BLE001
        return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--headed", action="store_true", help="Launch visible Chromium browser")
    args = parser.parse_args()

    procs: list[subprocess.Popen[bytes]] = []
    console_errors: list[str] = []
    page_errors: list[str] = []

    try:
        # 1. Start FastAPI backend if not already listening
        if not _is_listening("http://127.0.0.1:8000/health"):
            print("[setup] Starting FastAPI backend on http://127.0.0.1:8000 ...")
            backend_proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8000",
                ],
                cwd=str(BACKEND_DIR),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            procs.append(backend_proc)
            _wait_for_url("http://127.0.0.1:8000/health", timeout_s=30.0)
        print("[ok] Backend healthy at http://127.0.0.1:8000/health")

        # 2. Start Next.js frontend if not already listening
        if not _is_listening("http://localhost:3000"):
            print("[setup] Starting Next.js production server on http://localhost:3000 ...")
            npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
            web_proc = subprocess.Popen(
                [npm_cmd, "run", "start", "--", "-p", "3000"],
                cwd=str(WEB_DIR),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            procs.append(web_proc)
            _wait_for_url("http://localhost:3000", timeout_s=30.0)
        print("[ok] Frontend healthy at http://localhost:3000")

        # 3. Run Playwright E2E flow
        unique_tag = uuid.uuid4().hex[:6]
        biz_name = f"Playwright Dental {unique_tag}"
        owner_email = f"pw-{unique_tag}@smilecare.test"

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=not args.headed)
            context = browser.new_context(viewport={"width": 1366, "height": 900})
            page = context.new_page()

            page.on(
                "console",
                lambda msg: console_errors.append(f"{page.url}: {msg.text}")
                if msg.type == "error"
                else None,
            )
            page.on("pageerror", lambda err: page_errors.append(f"{page.url}: {err}"))

            # --- Route 1: Home Page ---
            print("[1/5] Checking Home Page (/)...")
            page.goto("http://localhost:3000/", wait_until="networkidle")
            assert page.get_by_role("link", name="Open Website Chat").is_visible()
            assert page.get_by_text("Website Chat Desk").is_visible()

            # --- Route 2: Onboarding ---
            print("[2/5] Testing Onboarding (/onboarding)...")
            page.goto("http://localhost:3000/onboarding", wait_until="networkidle")
            assert page.get_by_text("On hold · Optional").is_visible()
            assert page.get_by_text("WhatsApp on hold · Billing").is_visible()

            page.get_by_placeholder("SmileCare Dental Clinic").fill(biz_name)
            page.get_by_placeholder("Dr. Ananya Rao").fill("Dr. Kavita Rao")
            page.get_by_placeholder("ananya@smilecare.in").fill(owner_email)
            page.get_by_placeholder("+919820012345").fill("+919820099999")
            page.get_by_role("button", name="Save & Continue to Rate Card").click()

            # Wait for Step 2 (Rate Card)
            page.get_by_text("Index your verified rate card").wait_for(timeout=15000)

            rate_card = (
                "Teeth Scaling & Polishing: Rs. 1500 (30 mins)\n"
                "Root Canal Consultation: Rs. 500 (30 mins)\n"
                "Clinic Timings: Mon-Sat 10:00 AM to 7:00 PM (Sunday closed)"
            )
            page.get_by_placeholder("Teeth Scaling & Polishing").fill(rate_card)
            page.get_by_role("button", name="Index Knowledge").click()
            page.get_by_text("Indexed Chunks (1)").wait_for(timeout=30000)
            print("  [ok] Tenant created & rate card chunk indexed into pgvector")

            # Verify Steps 3 & 4 show On Hold badges
            page.get_by_role("button", name="Optional Integrations").click()
            page.get_by_text("Google Calendar (On Hold)").wait_for(timeout=5000)
            page.get_by_role("button", name="Continue to WhatsApp v4").click()
            page.get_by_text("WhatsApp Cloud API v4 (On Hold)").wait_for(timeout=5000)
            print("  [ok] Google Calendar & WhatsApp v4 clearly marked On Hold")

            # Jump straight to Website Chat
            page.get_by_role("link", name="Website Chat Desk").click()
            page.wait_for_url("**/chat?tenant=*", timeout=10000)

            # --- Route 3: Website Chat ---
            print("[3/5] Testing Website Chat (/chat) — RAG, Local Booking & Escalation...")
            page.get_by_text("WhatsApp: On Hold").wait_for(timeout=10000)
            page.get_by_text("Calendar: On Hold (Local Slots)").wait_for(timeout=10000)

            # 3a. Pricing RAG inquiry
            chat_input = page.get_by_role("textbox", name="Chat message")
            chat_input.fill("How much does Teeth Scaling cost?")
            page.get_by_role("button", name="Send").click()
            page.locator('[data-testid="chat-lead-state"]').wait_for(timeout=30000)
            # Wait until sending finishes and assistant message appears
            page.wait_for_function(
                """() => {
                    const el = document.querySelector('[data-testid="chat-lead-state"]');
                    return el && el.textContent && el.textContent.trim() !== 'NEW';
                }""",
                timeout=35000,
            )
            state_after_rag = page.locator('[data-testid="chat-lead-state"]').inner_text().strip()
            chat_text = page.get_by_label("Chat messages", exact=True).inner_text()
            print(f"  [ok] RAG turn complete -> state={state_after_rag}")
            assert "1500" in chat_text or "1,500" in chat_text, (
                f"Expected grounded price 1500 in chat reply, got:\n{chat_text}"
            )

            # 3b. Local Booking request (with Calendar on hold)
            chat_input.fill("I want to book an appointment for Teeth Scaling tomorrow")
            page.get_by_role("button", name="Send").click()
            page.wait_for_function(
                """() => {
                    const btn = Array.from(document.querySelectorAll('button')).find(b => b.textContent === 'Send');
                    return btn !== undefined;
                }""",
                timeout=35000,
            )
            page.wait_for_timeout(1500)
            state_after_booking = (
                page.locator('[data-testid="chat-lead-state"]').inner_text().strip()
            )
            print(f"  [ok] Booking turn complete -> state={state_after_booking}")
            if state_after_booking == "SLOT_PROPOSED":
                slot_btn = page.get_by_text("Proposed Local Slots").locator("..").locator("button").first
                if slot_btn.is_visible():
                    slot_btn.click()
                    page.wait_for_function(
                        """() => {
                            const el = document.querySelector('[data-testid="chat-lead-state"]');
                            return el && el.textContent && el.textContent.trim() === 'BOOKED';
                        }""",
                        timeout=35000,
                    )
                    print("  [ok] Confirmed local slot -> state=BOOKED (Calendar on hold)")

            # 3c. New customer + Escalation trigger
            page.get_by_role("button", name="+ New Customer").click()
            page.wait_for_timeout(400)
            chat_input.fill("Can you give me a 50% discount on teeth scaling?")
            page.get_by_role("button", name="Send").click()
            page.wait_for_function(
                """() => {
                    const el = document.querySelector('[data-testid="chat-lead-state"]');
                    return el && el.textContent && el.textContent.trim() === 'ESCALATED';
                }""",
                timeout=35000,
            )
            assert page.get_by_text("AI Paused (ESCALATED):").is_visible()
            print("  [ok] Discount request triggered ESCALATED and paused AI")

            # --- Route 4: Vendor Dashboard ---
            print("[4/5] Testing Vendor Dashboard (/dashboard)...")
            page.get_by_role("link", name="Inspect in Vendor Lead Log").click()
            page.wait_for_url("**/dashboard?tenant=*", timeout=10000)
            page.get_by_text("Read-Only Transcript & Critic Audit").wait_for(timeout=10000)
            assert page.get_by_text("ESCALATED").first.is_visible()

            # Toggle Draft Mode -> Auto-Pilot and verify persistence on reload
            page.get_by_role("button", name="Auto-Pilot").click()
            page.get_by_text("AI sends Critic-approved replies directly").wait_for(timeout=10000)
            page.reload(wait_until="networkidle")
            assert page.get_by_text("AI sends Critic-approved replies directly").is_visible()
            print("  [ok] Lead log visible & Auto-Pilot toggle persisted across reload")

            # --- Route 5: Founder Admin ---
            print("[5/5] Testing Founder Admin (/admin)...")
            page.goto("http://localhost:3000/admin", wait_until="networkidle")
            page.get_by_text(biz_name).wait_for(timeout=10000)
            print(f"  [ok] Tenant '{biz_name}' visible in Founder Admin ledger")

            browser.close()

        if console_errors or page_errors:
            print("[FAIL] Browser runtime errors detected:")
            for err in console_errors:
                print(f"  console.error: {err}")
            for err in page_errors:
                print(f"  pageerror: {err}")
            return 1

        print("\nALL PLAYWRIGHT E2E CHECKS PASSED WITH ZERO CONSOLE/PAGE ERRORS!")
        return 0
    finally:
        for proc in procs:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
