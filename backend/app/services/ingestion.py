"""Knowledge ingestion service: URL scraping, PDF/image OCR via Gemini, chunking, pgvector storage."""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from html.parser import HTMLParser
from typing import Any, Literal

import httpx
from google import genai
from google.genai import types
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.models import KnowledgeChunk
from app.services.embeddings import embed_texts, validate_embedding_dim
from app.services.usage import usage_context
from app.services.usage import record_usage

SourceType = Literal["url", "pdf", "image", "manual", "owner_command"]
EmbedFn = Callable[[list[str]], Awaitable[list[list[float]]]]

RATE_CARD_EXTRACTION_PROMPT = (
    "Extract all business information from this rate card, menu, brochure, or document.\n"
    "Preserve EVERY service name, exact price, currency, package detail, duration, address, "
    "and opening/closing hours verbatim.\n"
    "Format cleanly as plain text lines (e.g., 'Service Name: Rs. 1500 (45 mins)').\n"
    "Do NOT invent, estimate, or round any price or timing."
)


class _VisibleTextParser(HTMLParser):
    """Minimal stdlib HTML-to-text extractor skipping script/style tags."""

    SKIP_TAGS = {"script", "style", "noscript", "svg", "head"}

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in self.SKIP_TAGS:
            self._skip_depth += 1
        elif lower in {"p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            cleaned = data.strip()
            if cleaned:
                self._parts.append(cleaned + " ")

    def get_text(self) -> str:
        raw = "".join(self._parts)
        lines = [re.sub(r"\s+", " ", line).strip() for line in raw.splitlines()]
        return "\n".join(line for line in lines if line)


def html_to_text(html: str) -> str:
    parser = _VisibleTextParser()
    parser.feed(html)
    return parser.get_text()


def chunk_text(
    text: str,
    max_chars: int = 800,
    overlap_chars: int = 120,
) -> list[str]:
    """Split text into clean, line-aware overlapping chunks without breaking price lines."""
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("overlap_chars must be >= 0 and < max_chars")

    normalized = text.replace("\r\n", "\n").strip()
    if not normalized:
        return []

    lines = [line.strip() for line in normalized.split("\n") if line.strip()]
    if not lines:
        return []

    chunks: list[str] = []
    current_lines: list[str] = []
    current_len = 0

    for line in lines:
        # Handle single line longer than max_chars by splitting on sentence/word boundaries
        if len(line) > max_chars:
            if current_lines:
                chunks.append("\n".join(current_lines))
                current_lines = []
                current_len = 0
            start = 0
            while start < len(line):
                end = min(start + max_chars, len(line))
                if end < len(line):
                    space_idx = line.rfind(" ", start, end)
                    if space_idx > start + max_chars // 2:
                        end = space_idx
                piece = line[start:end].strip()
                if piece:
                    chunks.append(piece)
                if end >= len(line):
                    break
                start = max(end - overlap_chars, start + 1)
            continue

        added_len = len(line) + (1 if current_lines else 0)
        if current_len + added_len > max_chars and current_lines:
            chunks.append("\n".join(current_lines))
            # Retain tail lines up to overlap_chars for context continuity
            overlap_lines: list[str] = []
            overlap_len = 0
            for prev in reversed(current_lines):
                if overlap_len + len(prev) + 1 <= overlap_chars:
                    overlap_lines.insert(0, prev)
                    overlap_len += len(prev) + 1
                else:
                    break
            current_lines = overlap_lines
            current_len = sum(len(x) for x in current_lines) + max(0, len(current_lines) - 1)

        current_lines.append(line)
        current_len += len(line) + (1 if len(current_lines) > 1 else 0)

    if current_lines:
        chunks.append("\n".join(current_lines))

    return chunks


async def extract_text_from_url(url: str, timeout: float = 15.0) -> str:
    """Fetch a webpage and extract clean visible text."""
    async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as client:
        response = await client.get(
            url,
            headers={"User-Agent": "ZeroLeakageBot/1.0 (+https://example.com)"},
        )
        response.raise_for_status()
        content_type = response.headers.get("content-type", "")
        if "text/plain" in content_type:
            return response.text.strip()
        return html_to_text(response.text)


def _extract_media_sync(data: bytes, mime_type: str) -> tuple[str, dict[str, int], str]:
    """Returns (text, token_usage, model)."""
    settings = get_settings()
    if not settings.gemini_api_key or settings.gemini_api_key.startswith("your-"):
        raise RuntimeError("GEMINI_API_KEY is required for PDF/image extraction.")

    # Bounded per-attempt timeout (ms) so a stalled model can't hang the request.
    client = genai.Client(
        api_key=settings.gemini_api_key,
        http_options=types.HttpOptions(timeout=45_000),
    )
    models = [settings.gemini_reasoning_model]
    if settings.gemini_fast_model not in models:
        models.append(settings.gemini_fast_model)
    last_exc: Exception | None = None
    for model in models:
        try:
            response = client.models.generate_content(
                model=model,
                contents=[
                    types.Part.from_bytes(data=data, mime_type=mime_type),
                    RATE_CARD_EXTRACTION_PROMPT,
                ],
                config=types.GenerateContentConfig(temperature=0.0),
            )
        except Exception as exc:  # noqa: BLE001 - try the next model
            last_exc = exc
            continue
        meta = getattr(response, "usage_metadata", None)
        usage = {
            "prompt_tokens": int(getattr(meta, "prompt_token_count", 0) or 0),
            "completion_tokens": int(getattr(meta, "candidates_token_count", 0) or 0),
        }
        return (response.text or "").strip(), usage, model
    raise RuntimeError(f"Gemini extraction failed: {last_exc}") from last_exc


MIN_LOCAL_PDF_CHARS = 100
MAX_LOCAL_PDF_PAGES = 50


def _extract_pdf_text_local(data: bytes) -> str:
    """Exact text from a text-based PDF with no model call. Returns '' for scans/unreadable files."""
    try:
        import io

        import pdfplumber

        parts: list[str] = []
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pdf.pages[:MAX_LOCAL_PDF_PAGES]:
                text = (page.extract_text() or "").strip()
                if text:
                    parts.append(text)
        return "\n\n".join(parts).strip()
    except Exception:  # noqa: BLE001 - any parse failure falls back to Gemini
        return ""


async def extract_text_from_media(data: bytes, mime_type: str) -> str:
    """PDFs: read text locally (exact, free); scans and images: Gemini multimodal OCR."""
    if mime_type == "application/pdf":
        local = await asyncio.to_thread(_extract_pdf_text_local, data)
        if len(local) >= MIN_LOCAL_PDF_CHARS:
            return local
    started = time.monotonic()
    try:
        text, usage, model = await asyncio.to_thread(_extract_media_sync, data, mime_type)
    except Exception as exc:
        await record_usage(
            kind="ingestion",
            provider="gemini",
            model=get_settings().gemini_reasoning_model,
            success=False,
            error=str(exc),
            latency_ms=int((time.monotonic() - started) * 1000),
        )
        raise
    await record_usage(
        kind="ingestion",
        provider="gemini",
        model=model,
        prompt_tokens=usage["prompt_tokens"],
        completion_tokens=usage["completion_tokens"],
        latency_ms=int((time.monotonic() - started) * 1000),
    )
    return text


async def ingest_text(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    text: str,
    source_type: SourceType,
    source_label: str,
    metadata: dict[str, Any] | None = None,
    embed_fn: EmbedFn | None = None,
    max_chars: int = 800,
    overlap_chars: int = 120,
) -> list[KnowledgeChunk]:
    """Chunk, embed (768-dim), and store knowledge chunks scoped strictly to tenant_id."""
    chunks = chunk_text(text, max_chars=max_chars, overlap_chars=overlap_chars)
    if not chunks:
        return []

    settings = get_settings()
    expected_dim = settings.gemini_embedding_dim
    embedder = embed_fn or (lambda items: embed_texts(items, task_type="RETRIEVAL_DOCUMENT"))
    vectors = await embedder(chunks)

    if len(vectors) != len(chunks):
        raise ValueError(
            f"Embedder returned {len(vectors)} vectors for {len(chunks)} chunks."
        )

    rows: list[KnowledgeChunk] = []
    base_meta = dict(metadata or {})
    for idx, (chunk_str, vec) in enumerate(zip(chunks, vectors, strict=True)):
        validate_embedding_dim(vec, expected_dim)
        row = KnowledgeChunk(
            tenant_id=tenant_id,
            source_type=source_type,
            source_label=source_label,
            content=chunk_str,
            metadata_={**base_meta, "chunk_index": idx, "total_chunks": len(chunks)},
            embedding=vec,
            is_active=True,
        )
        db.add(row)
        rows.append(row)

    await db.commit()
    for row in rows:
        await db.refresh(row)
    return rows


async def update_chunk_content(
    db: AsyncSession,
    chunk: KnowledgeChunk,
    *,
    content: str,
    source_label: str | None = None,
    embed_fn: EmbedFn | None = None,
) -> KnowledgeChunk:
    """Replace one chunk's text, re-embed it, and keep its metadata."""
    settings = get_settings()
    embedder = embed_fn or (lambda items: embed_texts(items, task_type="RETRIEVAL_DOCUMENT"))
    vectors = await embedder([content])
    if len(vectors) != 1:
        raise ValueError(f"Embedder returned {len(vectors)} vectors for 1 chunk.")
    validate_embedding_dim(vectors[0], settings.gemini_embedding_dim)
    chunk.content = content
    chunk.embedding = vectors[0]
    if source_label:
        chunk.source_label = source_label
    await db.commit()
    await db.refresh(chunk)
    return chunk


async def deactivate_tenant_chunks(db: AsyncSession, tenant_id: uuid.UUID) -> int:
    """Soft-delete every active chunk of a tenant (no commit). Returns the count."""
    result = await db.execute(
        update(KnowledgeChunk)
        .where(KnowledgeChunk.tenant_id == tenant_id, KnowledgeChunk.is_active.is_(True))
        .values(is_active=False)
    )
    return int(result.rowcount or 0)


async def ingest_url(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    url: str,
    source_label: str | None = None,
    embed_fn: EmbedFn | None = None,
) -> list[KnowledgeChunk]:
    text = await extract_text_from_url(url)
    return await ingest_text(
        db,
        tenant_id=tenant_id,
        text=text,
        source_type="url",
        source_label=source_label or url,
        metadata={"url": url},
        embed_fn=embed_fn,
    )


async def ingest_media(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    data: bytes,
    mime_type: str,
    source_label: str,
    embed_fn: EmbedFn | None = None,
) -> list[KnowledgeChunk]:
    source_type: SourceType = "pdf" if mime_type == "application/pdf" else "image"
    with usage_context(tenant_id=tenant_id, agent_name="ingestion"):
        text = await extract_text_from_media(data, mime_type)
    return await ingest_text(
        db,
        tenant_id=tenant_id,
        text=text,
        source_type=source_type,
        source_label=source_label,
        metadata={"mime_type": mime_type},
        embed_fn=embed_fn,
    )


async def search_knowledge_chunks(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    query_embedding: list[float],
    top_k: int = 5,
) -> list[tuple[KnowledgeChunk, float]]:
    """Cosine similarity search strictly filtered by tenant_id and is_active = TRUE."""
    settings = get_settings()
    validate_embedding_dim(query_embedding, settings.gemini_embedding_dim)

    distance_expr = KnowledgeChunk.embedding.cosine_distance(query_embedding)
    stmt = (
        select(KnowledgeChunk, (1.0 - distance_expr).label("similarity"))
        .where(
            KnowledgeChunk.tenant_id == tenant_id,
            KnowledgeChunk.is_active.is_(True),
        )
        .order_by(distance_expr.asc())
        .limit(top_k)
    )
    result = await db.execute(stmt)
    return [(row[0], float(row[1])) for row in result.all()]
