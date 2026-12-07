"""Multi-provider structured LLM client with automatic rate-limit fallback.

Fallback order (configurable via LLM_FALLBACK_ORDER):
    1. Google Gemini (google-genai SDK)
    2. Groq (OpenAI-compatible REST API)
    3. OpenRouter (OpenAI-compatible REST API, free tier)
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Generic, Literal, TypeVar

import httpx
from google import genai
from google.genai import types
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.services.usage import record_usage

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
ModelTier = Literal["fast", "reasoning"]


class LLMProviderError(RuntimeError):
    """Raised when a single LLM provider fails (rate limit, network, or schema error)."""

    def __init__(self, provider: str, message: str, retryable: bool = True) -> None:
        super().__init__(f"[{provider}] {message}")
        self.provider = provider
        self.retryable = retryable


class AllProvidersFailedError(RuntimeError):
    """Raised when every configured LLM provider in the fallback chain failed."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("All LLM providers failed: " + " | ".join(errors))
        self.errors = errors


@dataclass(slots=True)
class LLMResult(Generic[T]):
    data: T
    provider: str
    model: str
    token_usage: dict[str, int] = field(default_factory=dict)


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    return cleaned


def _is_configured(api_key: str) -> bool:
    key = (api_key or "").strip()
    return bool(key) and not key.startswith("your-")


def _dedupe_models(models: list[str]) -> list[str]:
    """Strip whitespace, drop empty entries, and deduplicate preserving order."""
    seen: set[str] = set()
    result: list[str] = []
    for raw in models:
        cleaned = raw.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


_HTTP: httpx.AsyncClient | None = None
_HTTP_LOOP: asyncio.AbstractEventLoop | None = None


def _shared_http() -> httpx.AsyncClient:
    """One pooled client per event loop: skips a TLS handshake on every LLM call."""
    global _HTTP, _HTTP_LOOP
    loop = asyncio.get_running_loop()
    if _HTTP is None or _HTTP.is_closed or _HTTP_LOOP is not loop:
        _HTTP = httpx.AsyncClient(timeout=25.0)
        _HTTP_LOOP = loop
    return _HTTP


class MultiProviderLLMClient:
    """Executes structured Pydantic-validated LLM calls with automatic provider fallback."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._gemini_client: genai.Client | None = None

    def _get_gemini_client(self) -> genai.Client:
        if self._gemini_client is None:
            self._gemini_client = genai.Client(
                api_key=self.settings.gemini_api_key,
                http_options=types.HttpOptions(timeout=12000),
            )
        return self._gemini_client

    def _model_for(self, provider: str, tier: ModelTier) -> str:
        if provider == "gemini":
            return (
                self.settings.gemini_fast_model
                if tier == "fast"
                else self.settings.gemini_reasoning_model
            )
        if provider == "groq":
            return (
                self.settings.groq_fast_model
                if tier == "fast"
                else self.settings.groq_reasoning_model
            )
        if provider == "openrouter":
            return (
                self.settings.openrouter_fast_model
                if tier == "fast"
                else self.settings.openrouter_reasoning_model
            )
        raise ValueError(f"Unknown LLM provider: {provider}")

    def _call_gemini_sync(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[T],
        temperature: float,
    ) -> LLMResult[T]:
        client = self._get_gemini_client()
        response = client.models.generate_content(
            model=model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=temperature,
                response_mime_type="application/json",
                response_schema=response_schema,
            ),
        )
        raw_text = (response.text or "").strip()
        if not raw_text:
            raise LLMProviderError("gemini", "Empty response from Gemini.")

        parsed = response_schema.model_validate_json(_strip_json_fences(raw_text))
        usage: dict[str, int] = {}
        meta = getattr(response, "usage_metadata", None)
        if meta is not None:
            usage = {
                "prompt_tokens": int(getattr(meta, "prompt_token_count", 0) or 0),
                "completion_tokens": int(getattr(meta, "candidates_token_count", 0) or 0),
                "total_tokens": int(getattr(meta, "total_token_count", 0) or 0),
            }
        return LLMResult(data=parsed, provider="gemini", model=model, token_usage=usage)

    async def _call_openai_compat(
        self,
        *,
        provider: Literal["groq", "openrouter"],
        api_key: str,
        base_url: str,
        model: str,
        max_tokens: int,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[T],
        temperature: float,
    ) -> LLMResult[T]:
        schema_json = json.dumps(response_schema.model_json_schema(), ensure_ascii=False)
        enforced_system = (
            f"{system_prompt}\n\n"
            "CRITICAL: Return ONLY a valid JSON object strictly matching this JSON Schema. "
            "No markdown fences, no commentary.\n"
            f"JSON Schema:\n{schema_json}"
        )

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        if provider == "openrouter":
            headers["HTTP-Referer"] = self.settings.app_base_url
            headers["X-Title"] = "Zero-Leakage WhatsApp Lead SaaS"

        payload = {
            "model": model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": enforced_system},
                {"role": "user", "content": user_prompt},
            ],
        }

        url = f"{base_url.rstrip('/')}/chat/completions"
        resp = await _shared_http().post(url, headers=headers, json=payload)

        if resp.status_code >= 400:
            raise LLMProviderError(
                provider,
                f"HTTP {resp.status_code}: {resp.text[:300]}",
                retryable=resp.status_code in (408, 409, 429, 500, 502, 503, 504),
            )

        body = resp.json()
        choices = body.get("choices") or []
        if not choices:
            raise LLMProviderError(provider, "No choices returned in completion.")
        content = (choices[0].get("message", {}).get("content") or "").strip()
        if not content:
            raise LLMProviderError(provider, "Empty message content returned.")

        parsed = response_schema.model_validate_json(_strip_json_fences(content))
        raw_usage = body.get("usage") or {}
        usage = {
            "prompt_tokens": int(raw_usage.get("prompt_tokens", 0) or 0),
            "completion_tokens": int(raw_usage.get("completion_tokens", 0) or 0),
            "total_tokens": int(raw_usage.get("total_tokens", 0) or 0),
        }
        return LLMResult(data=parsed, provider=provider, model=model, token_usage=usage)

    async def _call_openai_compat_with_fallback(
        self,
        *,
        provider: Literal["groq", "openrouter"],
        api_key: str,
        base_url: str,
        candidate_models: list[str],
        max_tokens: int,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[T],
        temperature: float,
    ) -> LLMResult[T]:
        last_exc: Exception | None = None
        for idx, candidate in enumerate(candidate_models):
            try:
                return await self._call_openai_compat(
                    provider=provider,
                    api_key=api_key,
                    base_url=base_url,
                    model=candidate,
                    max_tokens=max_tokens,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    response_schema=response_schema,
                    temperature=temperature,
                )
            except Exception as exc:
                last_exc = exc
                if isinstance(exc, LLMProviderError) and (
                    "HTTP 401" in str(exc) or "HTTP 403" in str(exc)
                ):
                    raise
                if idx + 1 < len(candidate_models):
                    logger.warning(
                        "%s model '%s' failed (%s); falling back to '%s'",
                        provider,
                        candidate,
                        exc,
                        candidate_models[idx + 1],
                    )
        if isinstance(last_exc, LLMProviderError):
            raise last_exc
        raise LLMProviderError(provider, str(last_exc)) from last_exc

    async def _invoke_provider(
        self,
        *,
        provider: str,
        tier: ModelTier,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[T],
        temperature: float,
    ) -> LLMResult[T]:
        model = self._model_for(provider, tier)

        if provider == "gemini":
            if not _is_configured(self.settings.gemini_api_key):
                raise LLMProviderError("gemini", "GEMINI_API_KEY not configured.")
            candidate_models = [model]
            if tier == "reasoning" and self.settings.gemini_fast_model != model:
                candidate_models.append(self.settings.gemini_fast_model)
            last_exc: Exception | None = None
            for idx, candidate in enumerate(candidate_models):
                try:
                    return await asyncio.to_thread(
                        self._call_gemini_sync,
                        model=candidate,
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        response_schema=response_schema,
                        temperature=temperature,
                    )
                except Exception as exc:
                    last_exc = exc
                    if idx + 1 < len(candidate_models):
                        logger.warning(
                            "Gemini model '%s' failed (%s); falling back to '%s'",
                            candidate,
                            exc,
                            candidate_models[idx + 1],
                        )
            if isinstance(last_exc, LLMProviderError):
                raise last_exc
            raise LLMProviderError("gemini", str(last_exc)) from last_exc

        if provider == "groq":
            if not _is_configured(self.settings.groq_api_key):
                raise LLMProviderError("groq", "GROQ_API_KEY not configured.")
            if tier == "fast":
                candidate_models = _dedupe_models(
                    [model, "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
                )
            else:
                candidate_models = _dedupe_models(
                    [model, "openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
                )
            return await self._call_openai_compat_with_fallback(
                provider="groq",
                api_key=self.settings.groq_api_key,
                base_url=self.settings.groq_base_url,
                candidate_models=candidate_models,
                max_tokens=self.settings.groq_max_tokens,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                response_schema=response_schema,
                temperature=temperature,
            )

        if provider == "openrouter":
            if not _is_configured(self.settings.openrouter_api_key):
                raise LLMProviderError("openrouter", "OPENROUTER_API_KEY not configured.")
            candidate_models = _dedupe_models([model, "openrouter/free"])
            return await self._call_openai_compat_with_fallback(
                provider="openrouter",
                api_key=self.settings.openrouter_api_key,
                base_url=self.settings.openrouter_base_url,
                candidate_models=candidate_models,
                max_tokens=self.settings.openrouter_max_tokens,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                response_schema=response_schema,
                temperature=temperature,
            )

        raise LLMProviderError(provider, f"Unsupported provider '{provider}'.")

    async def generate_structured(
        self,
        *,
        tier: ModelTier,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[T],
        temperature: float = 0.0,
    ) -> LLMResult[T]:
        """Try each provider in LLM_FALLBACK_ORDER until one succeeds with valid JSON."""
        errors: list[str] = []
        for provider in self.settings.fallback_providers:
            started = time.monotonic()
            try:
                result = await self._invoke_provider(
                    provider=provider,
                    tier=tier,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    response_schema=response_schema,
                    temperature=temperature,
                )
            except Exception as exc:
                logger.warning("LLM provider '%s' failed, falling back: %s", provider, exc)
                errors.append(f"{provider}: {exc}")
                try:
                    planned_model = self._model_for(provider, tier)
                except ValueError:
                    planned_model = None
                await record_usage(
                    kind="llm",
                    provider=provider,
                    model=planned_model,
                    success=False,
                    error=str(exc),
                    latency_ms=int((time.monotonic() - started) * 1000),
                )
                continue
            await record_usage(
                kind="llm",
                provider=result.provider,
                model=result.model,
                prompt_tokens=result.token_usage.get("prompt_tokens", 0),
                completion_tokens=result.token_usage.get("completion_tokens", 0),
                latency_ms=int((time.monotonic() - started) * 1000),
            )
            return result

        raise AllProvidersFailedError(errors)


_default_llm_client: MultiProviderLLMClient | None = None


def get_llm_client() -> MultiProviderLLMClient:
    global _default_llm_client
    if _default_llm_client is None:
        _default_llm_client = MultiProviderLLMClient()
    return _default_llm_client
