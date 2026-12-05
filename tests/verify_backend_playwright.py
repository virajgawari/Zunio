"""Playwright browser verification for the separate FastAPI backend app (Render target).

Starts local uvicorn on 127.0.0.1:8000, opens Chromium via Playwright, verifies:
1. /health returns 200 with live Neon DB status == "ok"
2. /docs loads Swagger UI with 0 console/page errors
3. /internal/admin rejects unauthenticated requests (401 Basic Auth)
4. /internal/admin renders the Founder Console HTML cleanly with valid Basic Auth
5. /api/auth/register -> live tenant appears in /internal/admin -> /api/public/{slug} leaks zero PII -> /api/public/{slug}/session issues signed token
6. Cleans up the temporary test tenant from Neon PostgreSQL and shuts down uvicorn cleanly.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
BASE_URL = "http://127.0.0.1:8000"
ADMIN_SECRET = "playwright-test-secret"
SCREENSHOT_PATH = Path(
    os.environ.get(
        "BACKEND_CONSOLE_SCREENSHOT",
        str(REPO_ROOT / "tests" / "backend_internal_admin.png"),
    )
)


def wait_for_health(timeout_s: float = 20.0) -> dict:
    deadline = time.time() + timeout_s
    last_err = None
    while time.time() < deadline:
        try:
            r = httpx.get(f"{BASE_URL}/health", timeout=3.0)
            if r.status_code == 200:
                return r.json()
        except Exception as exc:
            last_err = exc
        time.sleep(0.4)
    raise RuntimeError(f"Backend did not become healthy within {timeout_s}s: {last_err}")


def cleanup_test_tenant(email: str) -> None:
    """Remove the temporary verification tenant from Neon PostgreSQL."""
    sys.path.insert(0, str(BACKEND_DIR))
    from scripts.migrate import resolve_database_url
    import psycopg

    db_url = resolve_database_url()
    with psycopg.connect(db_url, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM tenants WHERE owner_email = %s;", (email,))


def main() -> int:
    env = os.environ.copy()
    env["FOUNDER_ADMIN_SECRET"] = ADMIN_SECRET
    env["APP_ENV"] = "development"

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
        cwd=str(BACKEND_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    test_email = f"pw-backend-{int(time.time())}@verify.in"
    console_errors: list[str] = []
    page_errors: list[str] = []

    try:
        health = wait_for_health()
        print(f"[1/6] /health -> {health}")
        assert health["status"] == "ok", f"Unexpected health status: {health}"
        assert health["db"] == "ok", f"Expected live Neon db='ok', got: {health}"

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)

            # 2. Check /docs Swagger UI in unauthenticated context
            ctx_plain = browser.new_context()
            page_plain = ctx_plain.new_page()
            page_plain.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page_plain.on("pageerror", lambda err: page_errors.append(str(err)))

            docs_resp = page_plain.goto(f"{BASE_URL}/docs", wait_until="networkidle")
            assert docs_resp is not None and docs_resp.status == 200
            page_plain.wait_for_selector(".swagger-ui", timeout=10000)
            print("[2/6] /docs Swagger UI loaded cleanly in Chromium")

            # 3. Verify /internal/admin blocks unauthenticated browser requests with 401
            unauth_resp = page_plain.goto(f"{BASE_URL}/internal/admin", wait_until="domcontentloaded")
            assert unauth_resp is not None and unauth_resp.status == 401, (
                f"Expected 401 on unauthenticated /internal/admin, got {unauth_resp.status if unauth_resp else None}"
            )
            print("[3/6] /internal/admin unauthenticated -> 401 Basic Auth challenge verified")
            ctx_plain.close()

            # 4. Register a temporary test tenant via API, verify /api/public/{slug} & visitor session
            api_ctx = browser.new_context()
            reg = api_ctx.request.post(
                f"{BASE_URL}/api/auth/register",
                data={
                    "business_name": "Playwright Verify Dental",
                    "business_category": "clinic",
                    "owner_name": "Dr. Test",
                    "owner_email": test_email,
                    "owner_whatsapp_phone": "+919820012345",
                    "password": "VerifyPassword123!",
                },
            )
            assert reg.status == 201, f"Register failed ({reg.status}): {reg.text()}"
            reg_body = reg.json()
            slug = reg_body["tenant"]["public_slug"]
            assert slug.startswith("playwright-verify-dental")

            pub = api_ctx.request.get(f"{BASE_URL}/api/public/{slug}")
            assert pub.status == 200
            pub_json = pub.json()
            assert pub_json["business_name"] == "Playwright Verify Dental"
            assert "owner_email" not in pub_json
            assert "owner_password_hash" not in pub_json

            sess = api_ctx.request.post(f"{BASE_URL}/api/public/{slug}/session")
            assert sess.status == 200
            assert sess.json()["visitor_token"]
            print(f"[4/6] /api/auth/register + /api/public/{slug} + /session verified (0 PII leaked)")
            api_ctx.close()

            # 5. Open /internal/admin WITH valid Basic Auth in Chromium and screenshot it
            ctx_admin = browser.new_context(
                http_credentials={"username": "founder", "password": ADMIN_SECRET},
                viewport={"width": 1280, "height": 800},
            )
            page_admin = ctx_admin.new_page()
            page_admin.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page_admin.on("pageerror", lambda err: page_errors.append(str(err)))

            admin_resp = page_admin.goto(f"{BASE_URL}/internal/admin", wait_until="networkidle")
            assert admin_resp is not None and admin_resp.status == 200
            body_text = page_admin.locator("body").inner_text()
            assert "ZeroLeak Internal Founder Console" in body_text
            assert "Playwright Verify Dental" in body_text
            assert test_email in body_text

            SCREENSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
            page_admin.screenshot(path=str(SCREENSHOT_PATH), full_page=True)
            print(f"[5/6] /internal/admin rendered live tenant table in Chromium -> {SCREENSHOT_PATH}")
            ctx_admin.close()

            browser.close()

        # Filter out expected 401 browser network console log from step 3
        unexpected_console = [c for c in console_errors if "401" not in c]
        assert not unexpected_console, f"Unexpected console errors: {unexpected_console}"
        assert not page_errors, f"Uncaught page errors: {page_errors}"
        print("[6/6] PASS: 0 unexpected console errors, 0 uncaught page errors!")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        try:
            cleanup_test_tenant(test_email)
            print(f"[cleanup] Removed temporary tenant ({test_email}) from Neon PostgreSQL.")
        except Exception as exc:
            print(f"[cleanup] Warning: could not remove temporary tenant: {exc}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
