"""Application configuration via Pydantic v2 Settings."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_FILE = REPO_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App Environment
    app_env: str = "development"
    app_base_url: str = "http://localhost:8000"
    web_base_url: str = "http://localhost:3000"
    secret_key: str = "dev-secret-key-change-me"
    token_encryption_key: str = ""
    cron_secret: str = "dev-cron-secret"

    # Auth, RBAC & Rate Limiting (Phase 5)
    auth_required: bool = False
    invite_code: str = ""
    jwt_expire_minutes: int = 60 * 24 * 7  # 7 days
    visitor_token_expire_minutes: int = 60 * 24 * 30  # 30 days
    founder_admin_email: str = ""
    founder_admin_secret: str = ""
    founder_admin_password_hash: str = ""
    rate_limit_ip_per_minute: int = 20
    rate_limit_tenant_per_minute: int = 200
    trusted_proxy_hops: int = 1
    billing_live: bool = False

    # Neon PostgreSQL
    database_url: str = ""
    database_migration_url: str = ""

    # Multi-Provider LLM Fallback Chain
    llm_fallback_order: str = "openai,gemini,groq,openrouter"
    llm_circuit_breaker_seconds: int = 60

    # 1. Google Gemini (Primary)
    gemini_api_key: str = ""
    gemini_fast_model: str = "gemini-3.5-flash-lite"
    gemini_reasoning_model: str = "gemini-3.8-flash"
    gemini_embedding_model: str = "gemini-embedding-001"
    gemini_embedding_dim: int = 768
    gemini_timeout_ms: int = 12000

    # 2. Groq (Fallback 1 — OpenAI-compatible)
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_fast_model: str = "openai/gpt-oss-20b"
    groq_reasoning_model: str = "openai/gpt-oss-120b"
    groq_max_tokens: int = 1536

    # 3. OpenRouter (Fallback 2 — Free tier OpenAI-compatible)
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_fast_model: str = "openrouter/free"
    openrouter_reasoning_model: str = "openrouter/free"
    openrouter_max_tokens: int = 1024

    # 4. OpenAI (Primary in Option 2B)
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_fast_model: str = "gpt-5-nano"
    openai_reasoning_model: str = "gpt-5-mini"
    openai_fast_reasoning_effort: str = "minimal"
    openai_reasoning_effort: str = "low"
    openai_max_tokens: int = 1536
    openai_embedding_model: str = "text-embedding-3-small"
    openai_embedding_dim: int = 768
    embedding_provider: str = "openai"

    # Semantic Answer Cache & RAG Filtering
    semantic_cache_enabled: bool = True
    semantic_cache_threshold: float = 0.90
    semantic_cache_ttl_days: int = 14
    rag_min_similarity: float = 0.30

    # Website crawler + geocoding (OpenStreetMap Nominatim; keep the usage policy: 1 req/s, real UA)
    crawler_user_agent: str = "ZeroLeakageBot/1.0 (website sync for business owners)"
    nominatim_base_url: str = "https://nominatim.openstreetmap.org"
    nominatim_user_agent: str = "ZeroLeakageAgent/1.0"
    nominatim_email: str = ""
    geocoding_enabled: bool = True

    # "Coming soon" switches: the code stays, the endpoints return 403 until enabled.
    whatsapp_enabled: bool = False
    gcal_enabled: bool = False

    # Meta WhatsApp Cloud API (Embedded Signup v4)
    whatsapp_api_version: str = "v22.0"
    whatsapp_app_id: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_config_id: str = ""

    # Google Calendar OAuth 2.0
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/onboarding/gcal/callback"

    # Owner email notifications (Task 7.2) — Resend HTTP API
    resend_api_key: str = ""
    notify_from_email: str = "onboarding@resend.dev"

    # Billing: Razorpay Subscriptions (India)
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""

    # Billing: Dodo Payments (Global MoR)
    dodo_api_key: str = ""
    dodo_webhook_secret: str = ""

    @property
    def is_auth_enforced(self) -> bool:
        """Enforce mandatory JWT/admin auth in production or when AUTH_REQUIRED=true."""
        return self.auth_required or self.app_env.strip().lower() == "production"

    @property
    def fallback_providers(self) -> list[str]:
        return [p.strip().lower() for p in self.llm_fallback_order.split(",") if p.strip()]

    @property
    def async_database_url(self) -> tuple[str, dict[str, object]]:
        """Return (asyncpg_url, connect_args) normalized from Neon connection strings."""
        raw = self.database_url.strip()
        if not raw:
            return ("postgresql+asyncpg://localhost/neondb", {})

        if raw.startswith("postgresql://"):
            raw = raw.replace("postgresql://", "postgresql+asyncpg://", 1)
        elif raw.startswith("postgres://"):
            raw = raw.replace("postgres://", "postgresql+asyncpg://", 1)

        parsed = urlparse(raw)
        query_pairs = parse_qsl(parsed.query, keep_blank_values=True)
        connect_args: dict[str, object] = {}
        filtered_pairs: list[tuple[str, str]] = []

        for key, value in query_pairs:
            lower_key = key.lower()
            if lower_key in ("sslmode", "ssl"):
                if value.lower() in ("require", "verify-ca", "verify-full", "true"):
                    connect_args["ssl"] = "require"
            elif lower_key == "channel_binding":
                # asyncpg does not accept channel_binding as a query param
                continue
            else:
                filtered_pairs.append((key, value))

        clean_url = urlunparse(parsed._replace(query=urlencode(filtered_pairs)))
        return clean_url, connect_args


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
