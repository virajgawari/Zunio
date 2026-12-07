"""Customer image vision extraction service (Gemini primary + OpenRouter fallback).

Extracts concise factual details from customer-uploaded images (prescriptions,
reference photos, price/brochure screenshots, etc.) so the orchestrator can
reason over them without inventing medical advice or ungrounded prices.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import time

import httpx
from google import genai
from google.genai import types

from app.core.config import Settings, get_settings
from app.services.llm_client import AllProvidersFailedError, _dedupe_models, _is_configured
from app.services.usage import record_usage

logger = logging.getLogger(__name__)

ALLOWED_IMAGE_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB

VISION_EXTRACTION_PROMPT = (
    "You are reading an image shared by a customer in a business support chat.\n"
    "Summarize what is visibly shown in 2 to 4 concise factual bullet points:\n"
    "- Extract any visible text, service or product names, dates, times, or prices printed in the image.\n"
    "- If it is a photo (e.g., haircut/style reference, dental/skin concern, product item), describe the visible subject neutrally.\n"
    "Rules: Do NOT diagnose medical conditions, do NOT give medical advice, and do NOT invent prices or details not visible in the image."
)


def _build_prompt(user_caption: str) -> str:
    caption = (user_caption or "").strip()
    if not caption:
        return VISION_EXTRACTION_PROMPT
    return f"{VISION_EXTRACTION_PROMPT}\n\nCustomer's accompanying message: {caption}"


def _extract_gemini_sync(
    image_bytes: bytes,
    mime_type: str,
    prompt: str,
    settings: Settings,
) -> tuple[str, dict[str, int], str]:
    client = genai.Client(
        api_key=settings.gemini_api_key,
        http_options=types.HttpOptions(timeout=15000),
    )
    models = _dedupe_models([settings.gemini_reasoning_model, settings.gemini_fast_model])
    last_exc: Exception | None = None
    for model in models:
        try:
            response = client.models.generate_content(
                model=model,
                contents=[
                    types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                    prompt,
                ],
                config=types.GenerateContentConfig(temperature=0.1),
            )
            text = (response.text or "").strip()
            if not text:
                raise RuntimeError("Empty vision response from Gemini.")
            meta = getattr(response, "usage_metadata", None)
            usage = {
                "prompt_tokens": int(getattr(meta, "prompt_token_count", 0) or 0),
                "completion_tokens": int(getattr(meta, "candidates_token_count", 0) or 0),
            }
            return text, usage, model
        except Exception as exc:  # noqa: BLE001 - try fallback model
            last_exc = exc
            logger.warning("Gemini vision model %s failed: %s", model, exc)
    raise RuntimeError(f"Gemini vision failed: {last_exc}") from last_exc


async def _extract_openrouter(
    image_bytes: bytes,
    mime_type: str,
    prompt: str,
    settings: Settings,
) -> tuple[str, dict[str, int], str]:
    b64 = base64.b64encode(image_bytes).decode("ascii")
    data_url = f"data:{mime_type};base64,{b64}"
    headers = {
        "Authorization": f"Bearer {settings.openrouter_api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": settings.app_base_url,
        "X-Title": "Zero-Leakage WhatsApp Lead SaaS",
    }
    models = _dedupe_models([settings.openrouter_reasoning_model, "openrouter/free"])
    last_exc: Exception | None = None
    async with httpx.AsyncClient(timeout=25.0) as client:
        for model in models:
            payload = {
                "model": model,
                "max_tokens": 512,
                "temperature": 0.1,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    }
                ],
            }
            try:
                resp = await client.post(
                    f"{settings.openrouter_base_url.rstrip('/')}/chat/completions",
                    headers=headers,
                    json=payload,
                )
                if resp.status_code >= 400:
                    raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
                body = resp.json()
                text = (
                    (body.get("choices") or [{}])[0]
                    .get("message", {})
                    .get("content", "")
                    .strip()
                )
                if not text:
                    raise RuntimeError("Empty vision response from OpenRouter.")
                raw_usage = body.get("usage") or {}
                usage = {
                    "prompt_tokens": int(raw_usage.get("prompt_tokens") or 0),
                    "completion_tokens": int(raw_usage.get("completion_tokens") or 0),
                }
                return text, usage, model
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.warning("OpenRouter vision model %s failed: %s", model, exc)
    raise RuntimeError(f"OpenRouter vision failed: {last_exc}") from last_exc


async def extract_image_context(
    image_bytes: bytes,
    mime_type: str,
    user_caption: str = "",
    *,
    settings: Settings | None = None,
) -> tuple[str, str]:
    """Extract concise factual details from a customer image.

    Returns ``(extracted_text, provider_name)``.
    Raises ``ValueError`` on unsupported MIME type or oversized payload, and
    ``AllProvidersFailedError`` if no configured vision provider succeeds.
    """
    normalized_mime = (mime_type or "").strip().lower()
    if normalized_mime not in ALLOWED_IMAGE_MIME_TYPES:
        raise ValueError("Unsupported image format. Please upload a JPG, PNG, or WebP image.")
    if not image_bytes:
        raise ValueError("Uploaded image is empty.")
    if len(image_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("Image is too large. Maximum allowed size is 5 MB.")

    cfg = settings or get_settings()
    prompt = _build_prompt(user_caption)
    errors: list[str] = []

    if _is_configured(cfg.gemini_api_key):
        started = time.monotonic()
        try:
            text, usage, model = await asyncio.to_thread(
                _extract_gemini_sync, image_bytes, normalized_mime, prompt, cfg
            )
            await record_usage(
                kind="vision",
                provider="gemini",
                model=model,
                prompt_tokens=usage["prompt_tokens"],
                completion_tokens=usage["completion_tokens"],
                latency_ms=int((time.monotonic() - started) * 1000),
            )
            return text, "gemini"
        except Exception as exc:  # noqa: BLE001
            errors.append(f"gemini: {exc}")
            await record_usage(
                kind="vision",
                provider="gemini",
                model=cfg.gemini_reasoning_model,
                success=False,
                error=str(exc),
                latency_ms=int((time.monotonic() - started) * 1000),
            )

    if _is_configured(cfg.openrouter_api_key):
        started = time.monotonic()
        try:
            text, usage, model = await _extract_openrouter(
                image_bytes, normalized_mime, prompt, cfg
            )
            await record_usage(
                kind="vision",
                provider="openrouter",
                model=model,
                prompt_tokens=usage["prompt_tokens"],
                completion_tokens=usage["completion_tokens"],
                latency_ms=int((time.monotonic() - started) * 1000),
            )
            return text, "openrouter"
        except Exception as exc:  # noqa: BLE001
            errors.append(f"openrouter: {exc}")
            await record_usage(
                kind="vision",
                provider="openrouter",
                model=cfg.openrouter_reasoning_model,
                success=False,
                error=str(exc),
                latency_ms=int((time.monotonic() - started) * 1000),
            )

    if not errors:
        errors.append("No vision-capable provider configured.")
    raise AllProvidersFailedError(errors)
