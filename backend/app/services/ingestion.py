"""Knowledge ingestion service: URL scraping, PDF/image OCR via Gemini, chunking, pgvector storage."""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Literal
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from google import genai
from google.genai import types
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.models import KnowledgeChunk
from app.services.embeddings import embed_texts, validate_embedding_dim
from app.services.safe_fetch import fetch_page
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


BLOCK_TAGS = {"p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article"}


@dataclass
class ParsedPage:
    text: str = ""
    title: str = ""
    links: list[str] = field(default_factory=list)
    meta: dict[str, str] = field(default_factory=dict)
    json_ld: list[Any] = field(default_factory=list)


class _PageParser(HTMLParser):
    """Single-pass stdlib parser: visible text, title, links, meta/og tags and JSON-LD."""

    SKIP_TAGS = {"script", "style", "noscript", "svg", "head", "template"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: list[str] = []
        self._in_title = False
        self._title: list[str] = []
        self._ld_buf: list[str] | None = None
        self.links: list[str] = []
        self.meta: dict[str, str] = {}
        self.json_ld: list[Any] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        a = {k.lower(): (v or "") for k, v in attrs}
        if lower == "title":
            self._in_title = True
        elif lower == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content"):
                self.meta.setdefault(key, a["content"].strip())
        elif lower == "a" and a.get("href"):
            self.links.append(a["href"].strip())
        elif lower == "script" and "ld+json" in a.get("type", "").lower():
            self._ld_buf = []
        if lower in self.SKIP_TAGS:
            self._skip_depth += 1
        elif lower in BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower == "title":
            self._in_title = False
        if lower == "script" and self._ld_buf is not None:
            raw = "".join(self._ld_buf).strip()
            self._ld_buf = None
            try:
                self.json_ld.append(json.loads(raw))
            except ValueError:
                pass
        if lower in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._ld_buf is not None:
            self._ld_buf.append(data)
            return
        if self._in_title:
            self._title.append(data)
            return
        if self._skip_depth == 0:
            cleaned = data.strip()
            if cleaned:
                self._parts.append(cleaned + " ")

    def get_text(self) -> str:
        raw = "".join(self._parts)
        lines = [re.sub(r"\s+", " ", line).strip() for line in raw.splitlines()]
        return "\n".join(line for line in lines if line)

    def get_title(self) -> str:
        return re.sub(r"\s+", " ", "".join(self._title)).strip()


def parse_page(html: str, base_url: str = "") -> ParsedPage:
    parser = _PageParser()
    parser.feed(html)
    parser.close()
    links: list[str] = []
    for href in parser.links:
        if href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        links.append(urljoin(base_url, href) if base_url else href)
    return ParsedPage(
        text=parser.get_text(),
        title=parser.get_title(),
        links=links,
        meta=parser.meta,
        json_ld=parser.json_ld,
    )


def html_to_text(html: str) -> str:
    return parse_page(html).text


_TRACKING_PARAMS = {"gclid", "fbclid", "msclkid", "igshid", "mc_cid", "mc_eid"}


def normalize_url(url: str) -> str:
    """Drop fragment, tracking params and trailing slash so one page has one key."""
    parts = urlsplit(url.strip())
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    ]
    path = parts.path.rstrip("/") or "/"
    host = (parts.hostname or "").lower()
    netloc = host + (f":{parts.port}" if parts.port and parts.port not in (80, 443) else "")
    return urlunsplit((parts.scheme.lower(), netloc, path, urlencode(query), ""))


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
    """Fetch a webpage safely (public hosts only) and extract clean visible text."""
    _final, ctype, body = await fetch_page(url, timeout=timeout)
    if ctype == "text/plain":
        return body.strip()
    return html_to_text(body)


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


@dataclass
class IngestDoc:
    text: str
    source_type: SourceType
    source_label: str
    metadata: dict[str, Any] = field(default_factory=dict)


async def ingest_documents(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    docs: list[IngestDoc],
    embed_fn: EmbedFn | None = None,
    max_chars: int = 800,
    overlap_chars: int = 120,
    commit: bool = True,
) -> list[KnowledgeChunk]:
    """Chunk every document, embed all chunks in batches (one pass), store tenant-scoped rows."""
    planned: list[tuple[IngestDoc, int, int, str]] = []
    for doc in docs:
        pieces = chunk_text(doc.text, max_chars=max_chars, overlap_chars=overlap_chars)
        for idx, piece in enumerate(pieces):
            planned.append((doc, idx, len(pieces), piece))
    if not planned:
        return []

    expected_dim = get_settings().gemini_embedding_dim
    embedder = embed_fn or (lambda items: embed_texts(items, task_type="RETRIEVAL_DOCUMENT"))
    vectors = await embedder([p[3] for p in planned])
    if len(vectors) != len(planned):
        raise ValueError(f"Embedder returned {len(vectors)} vectors for {len(planned)} chunks.")

    rows: list[KnowledgeChunk] = []
    for (doc, idx, total, piece), vec in zip(planned, vectors, strict=True):
        validate_embedding_dim(vec, expected_dim)
        row = KnowledgeChunk(
            tenant_id=tenant_id,
            source_type=doc.source_type,
            source_label=doc.source_label,
            content=piece,
            metadata_={**doc.metadata, "chunk_index": idx, "total_chunks": total},
            embedding=vec,
            is_active=True,
        )
        db.add(row)
        rows.append(row)

    if commit:
        await db.commit()
        for row in rows:
            await db.refresh(row)
    else:
        await db.flush()
    return rows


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
    return await ingest_documents(
        db,
        tenant_id=tenant_id,
        docs=[IngestDoc(text, source_type, source_label, dict(metadata or {}))],
        embed_fn=embed_fn,
        max_chars=max_chars,
        overlap_chars=overlap_chars,
    )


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


async def deactivate_tenant_chunks(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    keep_source_types: tuple[str, ...] = (),
) -> int:
    """Soft-delete active chunks of a tenant (no commit), optionally keeping some source types."""
    stmt = update(KnowledgeChunk).where(
        KnowledgeChunk.tenant_id == tenant_id, KnowledgeChunk.is_active.is_(True)
    )
    if keep_source_types:
        stmt = stmt.where(KnowledgeChunk.source_type.not_in(keep_source_types))
    result = await db.execute(stmt.values(is_active=False))
    return int(result.rowcount or 0)


async def deactivate_url_chunks(db: AsyncSession, tenant_id: uuid.UUID, url: str) -> int:
    """Soft-delete the active chunks that came from one page URL (no commit)."""
    result = await db.execute(
        update(KnowledgeChunk)
        .where(
            KnowledgeChunk.tenant_id == tenant_id,
            KnowledgeChunk.is_active.is_(True),
            KnowledgeChunk.source_type == "url",
            KnowledgeChunk.metadata_["url"].astext == url,
        )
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
    """Fetch one public page, replace any earlier chunks for the same URL, store new ones."""
    url = normalize_url(url)
    text = await extract_text_from_url(url)
    await deactivate_url_chunks(db, tenant_id, url)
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
