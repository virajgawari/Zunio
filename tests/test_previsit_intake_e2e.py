"""Playwright E2E verification for Task 6.2: Pre-Visit Safety & Intake Rules UI in /onboarding."""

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
PORT = 3012
WEB_URL = f"http://127.0.0.1:{PORT}"

TENANT_ID = "11111111-1111-1111-1111-111111111111"

MOCK_TENANT = {
    "id": TENANT_ID,
    "business_name": "Aura Hair & Skin Salon",
    "business_category": "salon",
    "timezone": "Asia/Kolkata",
    "owner_name": "Meera",
    "owner_email": "meera@aurasalon.in",
    "owner_whatsapp_phone": "+919820012345",
    "public_slug": "aura-salon",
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
    "automation_mode": "draft",
    "billing_provider": None,
    "plan_tier": "starter",
    "plan_status": "trial",
    "trial_ends_at": None,
    "created_at": "2026-11-27T10:00:00Z",
}


def wait_for_web(timeout_s: float = 25.0) -> None:
    deadline = time.time() + timeout_s
    last_err = None
    while time.time() < deadline:
        try:
            r = httpx.get(f"{WEB_URL}/onboarding", timeout=3.0)
            if r.status_code == 200:
                return
        except Exception as exc:
            last_err = exc
        time.sleep(0.4)
    raise RuntimeError(f"Next.js server did not start within {timeout_s}s: {last_err}")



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
    saved_payloads: list[dict] = []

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
                method = route.request.method
                if method == "OPTIONS":
                    route.fulfill(
                        status=204,
                        headers={
                            "Access-Control-Allow-Origin": WEB_URL,
                            "Access-Control-Allow-Credentials": "true",
                            "Access-Control-Allow-Headers": "Content-Type",
                            "Access-Control-Allow-Methods": "GET, POST, PUT, OPTIONS",
                        },
                    )
                    return

                if url.endswith("/api/auth/me"):
                    _fulfill_json(route, MOCK_TENANT)
                elif url.endswith(f"/api/onboarding/tenants/{TENANT_ID}/intake-rules"):
                    if method == "PUT":
                        body = json.loads(route.request.post_data or "{}")
                        saved_payloads.append(body)
                        _fulfill_json(
                            route,
                            {"tenant_id": TENANT_ID, "rules": body.get("rules", [])},
                        )
                        return
                    _fulfill_json(route, {"tenant_id": TENANT_ID, "rules": []})
                elif f"/api/onboarding/tenants/{TENANT_ID}/knowledge" in url:
                    _fulfill_json(route, [])
                elif "/api/onboarding/tenants" in url:
                    _fulfill_json(route, [MOCK_TENANT])
                else:
                    route.continue_()

            page.route("**/api/**", _handler)

            page.goto(f"{WEB_URL}/onboarding", wait_until="networkidle")
            page.get_by_text("Pre-Visit Safety & Intake Questions").wait_for(timeout=8000)

            # 1. Click preset button
            page.get_by_role("button", name="+ Salon: Any allergies or recent dye?").click()
            page.get_by_text("Keratin").wait_for(timeout=5000)

            # 2. Add a custom rule
            page.get_by_placeholder("e.g. Keratin, Root Canal, All Services").fill("Root Canal")
            page.get_by_placeholder("e.g. Any scalp allergies or recent treatments?").fill(
                "First visit or follow-up?"
            )
            page.get_by_role("button", name="Add Rule").click()
            page.get_by_text("First visit or follow-up?", exact=True).wait_for(timeout=5000)

            # 3. Save Intake Rules
            page.get_by_role("button", name="Save Intake Rules").click()
            page.get_by_text("Saved 2 pre-visit safety & intake rule(s)").wait_for(timeout=5000)

            assert len(saved_payloads) == 1
            assert len(saved_payloads[0]["rules"]) == 2
            assert saved_payloads[0]["rules"][0]["service_keyword"] == "Keratin"
            assert saved_payloads[0]["rules"][1]["service_keyword"] == "Root Canal"

            browser.close()

        assert not console_errors, f"Console errors: {console_errors}"
        assert not page_errors, f"Page errors: {page_errors}"
        print("PLAYWRIGHT E2E PASSED: /onboarding Pre-Visit Safety & Intake Rules (0 console/page errors)")
        return 0
    finally:
        stop_server(proc)


if __name__ == "__main__":
    sys.exit(main())
