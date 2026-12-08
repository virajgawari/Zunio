"""FastAPI application entry point."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.admin import internal_router as internal_admin_router
from app.api.admin import router as admin_router
from app.api.admin_console import router as admin_console_router
from app.api.appointments import router as appointments_router
from app.api.auth import public_session_router
from app.api.auth import router as auth_router
from app.api.catalog import router as catalog_router
from app.api.chat import router as chat_router
from app.api.connect import oauth_router, websites_router
from app.api.cron import router as cron_router
from app.api.dashboard import router as dashboard_router
from app.api.external_booking import public_return_router
from app.api.external_booking import router as external_booking_router
from app.api.onboarding import router as onboarding_router
from app.api.public_chat import router as public_chat_router
from app.api.queue import desk_router, public_queue_router
from app.api.staff import router as staff_router
from app.api.webhooks_billing import router as billing_router
from app.api.webhooks_whatsapp import router as whatsapp_webhook_router
from app.core.config import Settings, get_settings
from app.core.db import dispose_engine, get_engine


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    yield
    await dispose_engine()


async def _check_db_status(settings: Settings) -> str:
    if not settings.database_url.strip():
        return "unconfigured"
    try:
        engine = get_engine()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return "ok"
    except Exception:
        return "unreachable"


def _max_body_bytes_for_path(path: str) -> int:
    if path.endswith("/knowledge/upload"):
        return 8 * 1024 * 1024  # 8 MB (base64 of 5 MB file + JSON overhead)
    if path.endswith("/messages/image"):
        return 6 * 1024 * 1024  # 6 MB (5 MB image + multipart overhead)
    if path.endswith("/products/csv"):
        return 2 * 1024 * 1024  # 2 MB
    if path.startswith("/api/webhooks/"):
        return 256 * 1024  # 256 KB
    return 1 * 1024 * 1024  # 1 MB default


class SecurityAndBodyLimitMiddleware:
    """Pure ASGI middleware enforcing per-path request body limits and security headers."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
                headers.setdefault("X-Frame-Options", "DENY")
            await send(message)

        max_bytes = _max_body_bytes_for_path(scope.get("path", ""))
        for name, val in scope.get("headers", []):
            if name == b"content-length":
                try:
                    if int(val.decode("latin-1")) > max_bytes:
                        resp = JSONResponse(
                            status_code=413,
                            content={"detail": "Request payload too large."},
                        )
                        await resp(scope, receive, send_with_headers)
                        return
                except ValueError:
                    resp = JSONResponse(
                        status_code=400,
                        content={"detail": "Invalid Content-Length header."},
                    )
                    await resp(scope, receive, send_with_headers)
                    return

        if scope.get("method", "").upper() in {"POST", "PUT", "PATCH"}:
            total = 0
            chunks: list[bytes] = []
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                total += len(chunk)
                if total > max_bytes:
                    resp = JSONResponse(
                        status_code=413,
                        content={"detail": "Request payload too large."},
                    )
                    await resp(scope, receive, send_with_headers)
                    return
                if chunk:
                    chunks.append(chunk)
                if not message.get("more_body", False):
                    break

            body = b"".join(chunks)
            sent_body = False

            async def replay_receive() -> Message:
                nonlocal sent_body
                if not sent_body:
                    sent_body = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return await receive()

            await self.app(scope, replay_receive, send_with_headers)
            return

        await self.app(scope, receive, send_with_headers)


class ExternalApiCorsMiddleware:
    """Allow cross-origin browser calls on `/api/v1/` and `/api/oauth/token` using header keys."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    @staticmethod
    def _is_external_path(path: str) -> bool:
        return path.startswith("/api/v1/") or path == "/api/oauth/token"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if not self._is_external_path(path):
            await self.app(scope, receive, send)
            return

        origin: str | None = None
        for name, val in scope.get("headers", []):
            if name == b"origin":
                origin = val.decode("latin-1").strip()
                break

        cors_headers: list[tuple[bytes, bytes]] = []
        if origin:
            cors_headers = [
                (b"access-control-allow-origin", origin.encode("latin-1")),
                (b"access-control-allow-methods", b"GET, POST, OPTIONS"),
                (
                    b"access-control-allow-headers",
                    b"Content-Type, X-ZeroLeak-Key, Authorization",
                ),
                (b"vary", b"Origin"),
            ]

        if scope.get("method", "").upper() == "OPTIONS":
            await send(
                {
                    "type": "http.response.start",
                    "status": 204,
                    "headers": cors_headers,
                }
            )
            await send({"type": "http.response.body", "body": b""})
            return

        async def send_with_cors(message: Message) -> None:
            if message["type"] == "http.response.start" and cors_headers:
                headers = MutableHeaders(scope=message)
                for k, v in cors_headers:
                    headers[k.decode("latin-1")] = v.decode("latin-1")
            await send(message)

        await self.app(scope, receive, send_with_cors)


def create_app(settings_override: Settings | None = None) -> FastAPI:
    settings = settings_override or get_settings()
    is_prod = settings.app_env.strip().lower() == "production"

    if is_prod:
        if (
            not settings.secret_key
            or settings.secret_key == "dev-secret-key-change-me"
            or len(settings.secret_key) < 32
        ):
            raise RuntimeError(
                "SECRET_KEY must be set to a strong >=32-char secret in production."
            )
        if not settings.cron_secret or settings.cron_secret == "dev-cron-secret":
            raise RuntimeError("CRON_SECRET must be set to a non-default value in production.")

    app = FastAPI(
        title="Zero-Leakage Multi-Agent Lead & Booking SaaS",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
    )

    origin_candidates = {settings.web_base_url.rstrip("/")}
    if not is_prod:
        origin_candidates.add("http://localhost:3000")
    allowed_origins = [o for o in origin_candidates if o]
    app.add_middleware(SecurityAndBodyLimitMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Visitor-Token", "X-Admin-Secret", "X-Cron-Secret"],
    )
    app.add_middleware(ExternalApiCorsMiddleware)

    app.include_router(auth_router)
    app.include_router(oauth_router)
    app.include_router(public_session_router)
    app.include_router(public_chat_router)
    app.include_router(public_return_router)
    app.include_router(external_booking_router)
    app.include_router(whatsapp_webhook_router)
    app.include_router(chat_router)
    app.include_router(cron_router)
    app.include_router(onboarding_router)
    app.include_router(catalog_router)
    app.include_router(dashboard_router)
    app.include_router(websites_router)
    app.include_router(appointments_router)
    app.include_router(desk_router)
    app.include_router(public_queue_router)
    app.include_router(staff_router)
    app.include_router(billing_router)
    app.include_router(admin_router)
    app.include_router(admin_console_router)
    app.include_router(internal_admin_router)

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, object]:
        db_status = await _check_db_status(settings)
        payload: dict[str, object] = {
            "status": "ok",
            "db": db_status,
            "env": settings.app_env,
        }
        if not is_prod:
            payload["llm_fallback_order"] = settings.fallback_providers
        return payload

    return app


app = create_app()
