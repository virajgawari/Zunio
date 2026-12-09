"""Embedding service using official google-genai SDK (768-dim vectors)."""

from __future__ import annotations

import asyncio
import math
import time
from collections import OrderedDict
from typing import Literal

from google import genai
from google.genai import types
import httpx

from app.core.config import get_settings
from app.services.usage import record_usage

EmbeddingTaskType = Literal["RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"]

EMBED_BATCH_SIZE = 100  # Gemini allows at most 100 texts per embed request
QUERY_CACHE_SIZE = 256
EMBED_MAX_RETRIES = 4
EMBED_RETRY_BASE_SECONDS = 2.0


def _l2_normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0.0:
        return vector
    return [x / norm for x in vector]


def validate_embedding_dim(vector: list[float], expected_dim: int = 768) -> list[float]:
    if len(vector) != expected_dim:
        raise ValueError(
            f"Expected embedding dimension {expected_dim}, got {len(vector)}."
        )
    return vector


class EmbeddingService:
    """Generates normalized 768-dimensional embeddings via Google Gemini."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        output_dim: int | None = None,
    ) -> None:
        settings = get_settings()
        self.provider = (settings.embedding_provider or "gemini").strip().lower()
        if self.provider == "openai":
            self.api_key = api_key if api_key is not None else settings.openai_api_key
            self.model = model or settings.openai_embedding_model
            self.output_dim = output_dim or settings.openai_embedding_dim
            self.openai_base_url = settings.openai_base_url
        else:
            self.api_key = api_key if api_key is not None else settings.gemini_api_key
            self.model = model or settings.gemini_embedding_model
            self.output_dim = output_dim or settings.gemini_embedding_dim
            self.openai_base_url = settings.openai_base_url
        self._client: genai.Client | None = None
        self._query_cache: OrderedDict[str, list[float]] = OrderedDict()

    @property
    def client(self) -> genai.Client:
        if self._client is None:
            if not self.api_key or self.api_key.startswith("your-"):
                raise RuntimeError("GEMINI_API_KEY is not configured for embeddings.")
            self._client = genai.Client(
                api_key=self.api_key,
                http_options=types.HttpOptions(timeout=15_000),
            )
        return self._client

    def _embed_sync(
        self,
        texts: list[str],
        task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        if not texts:
            return []

        response = self.client.models.embed_content(
            model=self.model,
            contents=texts,
            config=types.EmbedContentConfig(
                task_type=task_type,
                output_dimensionality=self.output_dim,
            ),
        )

        embeddings = response.embeddings or []
        if len(embeddings) != len(texts):
            raise RuntimeError(
                f"Embedding count mismatch: sent {len(texts)}, received {len(embeddings)}."
            )

        result: list[list[float]] = []
        for emb in embeddings:
            values = [float(v) for v in (emb.values or [])]
            validate_embedding_dim(values, self.output_dim)
            result.append(_l2_normalize(values))
        return result

    async def embed_texts(
        self,
        texts: list[str],
        task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), EMBED_BATCH_SIZE):
            vectors.extend(
                await self._embed_batch(texts[start : start + EMBED_BATCH_SIZE], task_type)
            )
        return vectors

    async def _embed_openai(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if not self.api_key or self.api_key.startswith("your-"):
            raise RuntimeError("OPENAI_API_KEY is not configured for embeddings.")
        url = f"{self.openai_base_url.rstrip('/')}/embeddings"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "input": texts,
            "dimensions": self.output_dim,
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"OpenAI embeddings HTTP {resp.status_code}: {resp.text[:300]}")
        body = resp.json()
        data = sorted(body.get("data") or [], key=lambda item: int(item.get("index", 0)))
        if len(data) != len(texts):
            raise RuntimeError(
                f"Embedding count mismatch: sent {len(texts)}, received {len(data)}."
            )
        result: list[list[float]] = []
        for item in data:
            values = [float(v) for v in (item.get("embedding") or [])]
            validate_embedding_dim(values, self.output_dim)
            result.append(_l2_normalize(values))
        return result

    async def _embed_with_retry(
        self, texts: list[str], task_type: EmbeddingTaskType
    ) -> list[list[float]]:
        """Retry rate-limit (429 / quota) errors with exponential backoff."""
        for attempt in range(EMBED_MAX_RETRIES + 1):
            try:
                if self.provider == "openai":
                    return await self._embed_openai(texts)
                return await asyncio.to_thread(self._embed_sync, texts, task_type)
            except Exception as exc:
                msg = str(exc).lower()
                rate_limited = "429" in msg or "resource_exhausted" in msg or "quota" in msg
                if not rate_limited or attempt >= EMBED_MAX_RETRIES:
                    raise
                await asyncio.sleep(EMBED_RETRY_BASE_SECONDS * (2**attempt))
        raise RuntimeError("unreachable")

    async def _embed_batch(
        self, texts: list[str], task_type: EmbeddingTaskType
    ) -> list[list[float]]:
        started = time.monotonic()
        # The embed API doesn't return token counts; ~4 chars per token is close enough
        # for cost tracking.
        approx_tokens = sum(len(t) for t in texts) // 4
        try:
            vectors = await self._embed_with_retry(texts, task_type)
        except Exception as exc:
            await record_usage(
                kind="embedding",
                provider=self.provider,
                model=self.model,
                prompt_tokens=approx_tokens,
                units=len(texts),
                success=False,
                error=str(exc),
                latency_ms=int((time.monotonic() - started) * 1000),
            )
            raise
        if texts:
            await record_usage(
                kind="embedding",
                provider=self.provider,
                model=self.model,
                prompt_tokens=approx_tokens,
                units=len(texts),
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        return vectors

    def get_cached_query_embedding(self, query: str) -> list[float] | None:
        key = query.strip()
        cached = self._query_cache.get(key)
        if cached is not None:
            self._query_cache.move_to_end(key)
        return cached

    async def embed_query(self, query: str) -> list[float]:
        key = query.strip()
        cached = self._query_cache.get(key)
        if cached is not None:
            self._query_cache.move_to_end(key)
            return cached
        vectors = await self.embed_texts([query], task_type="RETRIEVAL_QUERY")
        self._query_cache[key] = vectors[0]
        while len(self._query_cache) > QUERY_CACHE_SIZE:
            self._query_cache.popitem(last=False)
        return vectors[0]


_default_service: EmbeddingService | None = None


def get_embedding_service() -> EmbeddingService:
    global _default_service
    if _default_service is None:
        _default_service = EmbeddingService()
    return _default_service


async def embed_texts(
    texts: list[str],
    task_type: EmbeddingTaskType = "RETRIEVAL_DOCUMENT",
) -> list[list[float]]:
    return await get_embedding_service().embed_texts(texts, task_type=task_type)


async def embed_query(query: str) -> list[float]:
    return await get_embedding_service().embed_query(query)


def get_cached_query_embedding(query: str) -> list[float] | None:
    return get_embedding_service().get_cached_query_embedding(query)
