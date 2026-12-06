"""FastAPI application entry point."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.admin import internal_router as internal_admin_router
from app.api.admin import router as admin_router
from app.api.admin_console import router as admin_console_router
from app.api.appointments import router as appointments_router
from app.api.auth import public_session_router
from app.api.auth import router as auth_router
from app.api.catalog import router as catalog_router
from app.api.chat import router as chat_router
from app.api.cron import router as cron_router
from app.api.dashboard import router as dashboard_router
from app.api.onboarding import router as onboarding_router
from app.api.public_chat import router as public_chat_router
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


def create_app(settings_override: Settings | None = None) -> FastAPI:
    settings = settings_override or get_settings()
    is_prod = settings.app_env.strip().lower() == "production"

    app = FastAPI(
        title="Zero-Leakage Multi-Agent Lead & Booking SaaS",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
    )

    allowed_origins = [o for o in {settings.web_base_url.rstrip("/"), "http://localhost:3000"} if o]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth_router)
    app.include_router(public_session_router)
    app.include_router(public_chat_router)
    app.include_router(whatsapp_webhook_router)
    app.include_router(chat_router)
    app.include_router(cron_router)
    app.include_router(onboarding_router)
    app.include_router(catalog_router)
    app.include_router(dashboard_router)
    app.include_router(appointments_router)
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
