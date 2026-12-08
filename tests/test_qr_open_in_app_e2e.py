"""Playwright E2E verification for QR Open-in-App & Browser Chooser + URL State Handoff."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = REPO_ROOT / "web"
PORT = 3015
WEB_URL = f"http://127.0.0.1:{PORT}"

SLUG = "smilecare-dental"

ANDROID_UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Mobile Safari/537.36"
)
DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)
CUSTOMER_APP_UA = (
    "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 ZeroLeakCustomerApp/1.0"
)

MOCK_BUSINESS = {
    "slug": SLUG,
    "business_name": "SmileCare Dental Clinic",
    "business_category": "clinic",
    "timezone": "Asia/Kolkata",
    "working_hours": {"mon": ["10:00", "19:00"]},
    "welcome_message": "Welcome to SmileCare!",
    "booking_enabled": True,
    "booking_mode": "queue",
}

MOCK_HISTORY = {
    "slug": SLUG,
    "visitor_id": "vis-1",
    "customer_name": None,
    "contact_phone": None,
    "owner_notified": False,
    "preferred_language": "en",
    "lead_state": "NEW",
    "interested_service": None,
    "proposed_slots": [],
    "appointment": None,
    "queue_token": None,
    "messages": [],
}

MOCK_QUEUE = {
    "business_name": "SmileCare Dental Clinic",
    "public_slug": SLUG,
    "booking_mode": "queue",
    "queue_date": "2026-12-08",
    "session_key": "morning",
    "session_label": "Morning OPD",
    "sessions": [
        {
            "session_key": "morning",
            "label": "Morning OPD",
            "start_time": "09:00",
            "end_time": "13:00",
        }
    ],
    "now_serving_number": 4,
    "waiting_count": 3,
    "est_wait_minutes": 15,
    "avg_token_minutes": 5,
    "queue_paused": False,
    "my_token": None,
}


def wait_for_web(timeout_s: float = 25.0) -> None:
    deadline = time.time() + timeout_s
    last_err = None
    while time.time() < deadline:
        try:
            r = httpx.get(f"{WEB_URL}/app", timeout=3.0)
            if r.status_code == 200:
                return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        time.sleep(0.4)
    raise RuntimeError(f"Next.js server not ready on {WEB_URL}: {last_err}")


def install_public_api_mocks(
    context,
    session_posts: list[dict],
    queue_queries: list[dict[str, list[str]]],
) -> None:
    cors_headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "*",
    }

    def fulfill_json(route, data: dict, status: int = 200) -> None:
        if route.request.method == "OPTIONS":
            route.fulfill(status=204, headers=cors_headers)
            return
        route.fulfill(
            status=status,
            content_type="application/json",
            headers=cors_headers,
            body=json.dumps(data),
        )

    def handle_public_route(route) -> None:
        req = route.request
        if req.method == "OPTIONS":
            route.fulfill(status=204, headers=cors_headers)
            return

        parsed = urlparse(req.url)
        path = parsed.path

        if path == "/api/public/businesses":
            fulfill_json(route, {"businesses": []})
            return

        if path == f"/api/public/{SLUG}":
            fulfill_json(route, MOCK_BUSINESS)
            return

        if path == f"/api/public/{SLUG}/session":
            body: dict = {}
            if req.post_data:
                try:
                    body = json.loads(req.post_data)
                except json.JSONDecodeError:
                    body = {}
            session_posts.append(body)
            token = body.get("visitor_token") or "vt-test-123"
            fulfill_json(route, {"visitor_token": token, "visitor_id": "vis-1"})
            return

        if path == f"/api/public/{SLUG}/history":
            fulfill_json(route, MOCK_HISTORY)
            return

        if path == f"/api/public/{SLUG}/queue":
            queue_queries.append(parse_qs(parsed.query))
            fulfill_json(route, MOCK_QUEUE)
            return

        route.continue_()

    context.route("**/api/public/**", handle_public_route)
    context.route(
        "**/api/auth/me",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            headers=cors_headers,
            body="null",
        ),
    )


def attach_error_listeners(page, console_errors: list[str], page_errors: list[str]) -> None:
    page.on(
        "console",
        lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
    )
    page.on("pageerror", lambda err: page_errors.append(str(err)))


def main() -> int:
    next_bin = WEB_DIR / "node_modules" / "next" / "dist" / "bin" / "next"
    server = subprocess.Popen(
        ["node", str(next_bin), "start", "-p", str(PORT)],
        cwd=str(WEB_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    console_errors: list[str] = []
    page_errors: list[str] = []

    try:
        wait_for_web()
        print(f"[ok] Next.js server ready on {WEB_URL}")

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)

            # ------------------------------------------------------------------
            # 1. Android UA on /b/smilecare-dental (chooser card + dismissal)
            # ------------------------------------------------------------------
            session_posts_1: list[dict] = []
            queue_queries_1: list[dict[str, list[str]]] = []
            ctx1 = browser.new_context(user_agent=ANDROID_UA)
            install_public_api_mocks(ctx1, session_posts_1, queue_queries_1)
            page1 = ctx1.new_page()
            attach_error_listeners(page1, console_errors, page_errors)

            page1.goto(f"{WEB_URL}/b/{SLUG}", wait_until="domcontentloaded")
            card = page1.locator('[data-testid="qr-app-download-prompt"]')
            card.wait_for(state="visible", timeout=15000)

            page1.wait_for_function(
                """() => {
                    const el = document.querySelector('[data-testid="open-in-app-btn"]');
                    return el && el.getAttribute('href') && el.getAttribute('href') !== '#';
                }""",
                timeout=10000,
            )
            href1 = page1.locator('[data-testid="open-in-app-btn"]').get_attribute("href")
            assert href1 is not None
            expected_prefix = (
                f"intent://b/{SLUG}?vt=vt-test-123"
                "#Intent;scheme=zeroleak;package=com.zeroleak.customer;S.browser_fallback_url="
            )
            assert href1.startswith(expected_prefix), f"Unexpected Android href: {href1}"
            assert "%2Fdownloads%2Fzeroleak-customer.apk" in href1, f"Missing APK fallback in {href1}"
            assert href1.endswith(";end"), f"Missing ;end suffix in {href1}"

            apk_href = page1.locator('[data-testid="download-apk-link"]').get_attribute("href")
            assert apk_href == "/downloads/zeroleak-customer.apk", f"Unexpected APK href: {apk_href}"

            page1.locator('[data-testid="continue-in-browser-btn"]').click()
            card.wait_for(state="hidden", timeout=5000)
            dismissed_val = page1.evaluate("() => window.sessionStorage.getItem('zl_app_prompt_dismissed')")
            assert dismissed_val == "1", f"Expected sessionStorage dismissal '1', got {dismissed_val!r}"

            page1.reload(wait_until="domcontentloaded")
            page1.get_by_text("SmileCare Dental Clinic").wait_for(state="visible", timeout=10000)
            assert card.count() == 0 or not card.is_visible(), "Chooser card reappeared after reload"
            ctx1.close()
            print("[ok] Scenario 1: Android UA /b/[slug] chooser card + intent:// href + dismissal verified")

            # ------------------------------------------------------------------
            # 2. Desktop UA on /b/smilecare-dental?mode=chat&vt=vt-handoff-999
            # ------------------------------------------------------------------
            session_posts_2: list[dict] = []
            queue_queries_2: list[dict[str, list[str]]] = []
            ctx2 = browser.new_context(user_agent=DESKTOP_UA)
            install_public_api_mocks(ctx2, session_posts_2, queue_queries_2)
            page2 = ctx2.new_page()
            attach_error_listeners(page2, console_errors, page_errors)

            page2.goto(f"{WEB_URL}/b/{SLUG}?mode=chat&vt=vt-handoff-999", wait_until="domcontentloaded")
            bar2 = page2.locator('[data-testid="open-in-app-bar"]')
            bar2.wait_for(state="visible", timeout=15000)

            assert any(
                p_body.get("visitor_token") == "vt-handoff-999" for p_body in session_posts_2
            ), f"Expected /session POST with visitor_token='vt-handoff-999', got {session_posts_2}"

            search2 = page2.evaluate("() => window.location.search")
            assert "mode=chat" in search2 and "vt=" not in search2, (
                f"Expected mode=chat and stripped vt in URL search, got {search2!r}"
            )

            page2.wait_for_function(
                """() => {
                    const el = document.querySelector('[data-testid="open-in-app-btn"]');
                    return el && el.getAttribute('href') && el.getAttribute('href') !== '#';
                }""",
                timeout=10000,
            )
            href2 = page2.locator('[data-testid="open-in-app-btn"]').get_attribute("href")
            assert href2 == f"zeroleak://b/{SLUG}?mode=chat&vt=vt-handoff-999", (
                f"Unexpected desktop deep link href: {href2}"
            )
            ctx2.close()
            print("[ok] Scenario 2: Desktop UA /b/[slug]?mode=chat&vt=... handoff + zeroleak:// href verified")

            # ------------------------------------------------------------------
            # 3. Android UA on /q/smilecare-dental?session=morning&phone=%2B919820012345
            # ------------------------------------------------------------------
            session_posts_3: list[dict] = []
            queue_queries_3: list[dict[str, list[str]]] = []
            ctx3 = browser.new_context(user_agent=ANDROID_UA)
            install_public_api_mocks(ctx3, session_posts_3, queue_queries_3)
            page3 = ctx3.new_page()
            attach_error_listeners(page3, console_errors, page_errors)

            page3.goto(
                f"{WEB_URL}/q/{SLUG}?session=morning&phone=%2B919820012345",
                wait_until="domcontentloaded",
            )
            bar3 = page3.locator('[data-testid="open-in-app-bar"]')
            bar3.wait_for(state="visible", timeout=15000)

            stored_phone = page3.evaluate(
                f"() => window.localStorage.getItem('zl_queue_phone_{SLUG}')"
            )
            assert stored_phone == "+919820012345", f"Expected stored phone '+919820012345', got {stored_phone!r}"

            search3 = page3.evaluate("() => window.location.search")
            assert "session=morning" in search3 and "phone=" not in search3, (
                f"Expected session=morning and stripped phone in URL search, got {search3!r}"
            )

            assert any(
                q.get("session_key") == ["morning"] and q.get("phone") == ["+919820012345"]
                for q in queue_queries_3
            ), f"Expected /queue request with session_key=morning and phone=+919820012345, got {queue_queries_3}"

            page3.wait_for_function(
                """() => {
                    const el = document.querySelector('[data-testid="open-in-app-btn"]');
                    return el && el.getAttribute('href') && el.getAttribute('href') !== '#';
                }""",
                timeout=10000,
            )
            href3 = page3.locator('[data-testid="open-in-app-btn"]').get_attribute("href")
            assert href3 is not None
            expected_q_prefix = (
                f"intent://q/{SLUG}?session=morning&phone=%2B919820012345"
                "#Intent;scheme=zeroleak;package=com.zeroleak.customer;S.browser_fallback_url="
            )
            assert href3.startswith(expected_q_prefix) and href3.endswith(";end"), (
                f"Unexpected queue Android href: {href3}"
            )

            page3.locator('[data-testid="continue-in-browser-btn"]').click()
            bar3.wait_for(state="hidden", timeout=5000)
            ctx3.close()
            print("[ok] Scenario 3: Android UA /q/[slug] session/phone handoff + intent:// href + dismissal verified")

            # ------------------------------------------------------------------
            # 4. Customer App UA (ZeroLeakCustomerApp/1.0) hides all prompts
            # ------------------------------------------------------------------
            session_posts_4: list[dict] = []
            queue_queries_4: list[dict[str, list[str]]] = []
            ctx4 = browser.new_context(user_agent=CUSTOMER_APP_UA)
            install_public_api_mocks(ctx4, session_posts_4, queue_queries_4)
            page4 = ctx4.new_page()
            attach_error_listeners(page4, console_errors, page_errors)

            for route_path in [
                f"/b/{SLUG}",
                f"/b/{SLUG}?mode=chat",
                f"/q/{SLUG}",
                "/app",
            ]:
                page4.goto(f"{WEB_URL}{route_path}", wait_until="domcontentloaded")
                page4.wait_for_timeout(800)
                assert page4.locator('[data-testid="qr-app-download-prompt"]').count() == 0, (
                    f"Chooser prompt unexpectedly visible in CustomerApp UA on {route_path}"
                )
                assert page4.locator('[data-testid="open-in-app-bar"]').count() == 0, (
                    f"Open-in-App bar unexpectedly visible in CustomerApp UA on {route_path}"
                )
            ctx4.close()
            print("[ok] Scenario 4: ZeroLeakCustomerApp/1.0 UA hides Open-in-App prompts on all 4 routes")

            browser.close()

        assert not console_errors, f"Console errors observed: {console_errors}"
        assert not page_errors, f"Uncaught page errors observed: {page_errors}"
        print("[ok] Zero console errors and zero page errors across all scenarios")
        return 0
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()


if __name__ == "__main__":
    raise SystemExit(main())
