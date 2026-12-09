"""Tenant-scoped cache of approved FAQ/price answers (in-process LRU, TTL).

Safety model:
- The key includes a fingerprint of the retrieved knowledge chunks (ids + content hash), so
  any edit, re-upload or deletion of knowledge changes the key and old answers are never
  served (automatic invalidation, no hooks needed).
- Keys are namespaced by tenant_id; one tenant can never read another tenant's entry.
- Callers must only store critic-approved, sufficient-context RAG answers for FAQ/price
  intents, and must still run the deterministic critic price check on a hit.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import time
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.schemas import RagOutput, RetrievedChunk
from app.core.models import SemanticAnswerCache

logger = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 7 * 24 * 3600
CACHE_MAX_ENTRIES = 2000
SEMANTIC_L1_MAX_ENTRIES = 2000
MIN_QUERY_CHARS = 8

_WS = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\sऀ-ॿ]", flags=re.UNICODE)
_ANAPHORA_RE = re.compile(
    r"\b(?:it|its|that|this|those|these|them|same|above|previous|iska|uska|usme|isme|yeh|woh)\b",
    flags=re.IGNORECASE,
)
_FOLLOWUP_PREFIX_RE = re.compile(
    r"^(?:and|also|what about|how about|aur|or)\b",
    flags=re.IGNORECASE,
)


@dataclass(slots=True)
class _SemanticEntry:
    tenant_id: uuid.UUID
    language: str
    variant: str
    fingerprint: str
    extracted_service: str
    embedding: list[float]
    payload: str
    stored_at: float


_store: OrderedDict[str, tuple[float, str]] = OrderedDict()
_semantic_store: OrderedDict[str, _SemanticEntry] = OrderedDict()


def _norm_service(service: str | None) -> str:
    return (service or "").strip().lower()


def is_self_contained_query(text: str) -> bool:
    """Return True when a question can be answered without prior conversation turns."""
    norm = normalize_query(text)
    if len(norm) < MIN_QUERY_CHARS:
        return False
    if _FOLLOWUP_PREFIX_RE.match(norm):
        return False
    if _ANAPHORA_RE.search(norm):
        return False
    return True


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def normalize_query(text: str) -> str:
    return _WS.sub(" ", _PUNCT.sub(" ", text.lower())).strip()


def chunk_fingerprint(chunks: Iterable[RetrievedChunk]) -> str:
    h = hashlib.sha256()
    for c in sorted(chunks, key=lambda c: str(c.chunk_id)):
        h.update(str(c.chunk_id).encode())
        h.update(hashlib.sha256(c.content.encode()).digest())
    return h.hexdigest()[:24]


def make_key(
    tenant_id: uuid.UUID,
    language: str,
    query_text: str,
    chunks: Iterable[RetrievedChunk],
    variant: str = "",
) -> str | None:
    norm = normalize_query(query_text)
    if len(norm) < MIN_QUERY_CHARS:
        return None
    return f"{tenant_id}|{language}|{variant}|{norm}|{chunk_fingerprint(chunks)}"


def get(key: str | None, *, now: float | None = None) -> RagOutput | None:
    if key is None:
        return None
    entry = _store.get(key)
    if entry is None:
        return None
    stored_at, payload = entry
    if (now if now is not None else time.time()) - stored_at > CACHE_TTL_SECONDS:
        _store.pop(key, None)
        return None
    _store.move_to_end(key)
    return RagOutput.model_validate_json(payload)


def put(key: str | None, output: RagOutput, *, now: float | None = None) -> None:
    if key is None:
        return
    _store[key] = (now if now is not None else time.time(), output.model_dump_json())
    _store.move_to_end(key)
    while len(_store) > CACHE_MAX_ENTRIES:
        _store.popitem(last=False)


def evict(key: str | None) -> None:
    if key is not None:
        _store.pop(key, None)


def invalidate_tenant(tenant_id: uuid.UUID) -> int:
    prefix = f"{tenant_id}|"
    doomed = [k for k in _store if k.startswith(prefix)]
    for k in doomed:
        _store.pop(k, None)
    sem_doomed = [k for k, entry in _semantic_store.items() if entry.tenant_id == tenant_id]
    for k in sem_doomed:
        _semantic_store.pop(k, None)
    return len(doomed) + len(sem_doomed)


def clear() -> None:
    _store.clear()
    _semantic_store.clear()


def put_semantic_l1(
    *,
    tenant_id: uuid.UUID,
    language: str,
    variant: str,
    fingerprint: str,
    query_embedding: list[float],
    output: RagOutput,
    extracted_service: str | None = None,
    now: float | None = None,
) -> str:
    entry_key = f"{tenant_id}|{language}|{variant}|{fingerprint}|{uuid.uuid4().hex[:12]}"
    _semantic_store[entry_key] = _SemanticEntry(
        tenant_id=tenant_id,
        language=language,
        variant=variant,
        fingerprint=fingerprint,
        extracted_service=_norm_service(extracted_service),
        embedding=list(query_embedding),
        payload=output.model_dump_json(),
        stored_at=now if now is not None else time.time(),
    )
    _semantic_store.move_to_end(entry_key)
    while len(_semantic_store) > SEMANTIC_L1_MAX_ENTRIES:
        _semantic_store.popitem(last=False)
    return entry_key


def get_semantic_l1(
    *,
    tenant_id: uuid.UUID,
    language: str,
    variant: str,
    fingerprint: str,
    query_embedding: list[float],
    extracted_service: str | None = None,
    threshold: float = 0.90,
    now: float | None = None,
) -> tuple[str, RagOutput] | None:
    if not query_embedding:
        return None
    current_ts = now if now is not None else time.time()
    req_service = _norm_service(extracted_service)
    best_key: str | None = None
    best_sim = -1.0
    best_payload: str | None = None
    expired: list[str] = []

    for key, entry in _semantic_store.items():
        if current_ts - entry.stored_at > CACHE_TTL_SECONDS:
            expired.append(key)
            continue
        if (
            entry.tenant_id != tenant_id
            or entry.language != language
            or entry.variant != variant
            or entry.fingerprint != fingerprint
        ):
            continue
        if entry.extracted_service != req_service:
            continue
        sim = cosine_similarity(query_embedding, entry.embedding)
        if sim >= threshold and sim > best_sim:
            best_sim = sim
            best_key = key
            best_payload = entry.payload

    for key in expired:
        _semantic_store.pop(key, None)

    if best_key is None or best_payload is None:
        return None
    _semantic_store.move_to_end(best_key)
    return best_key, RagOutput.model_validate_json(best_payload)


def evict_semantic_l1(entry_key: str | None) -> None:
    if entry_key is not None:
        _semantic_store.pop(entry_key, None)


@asynccontextmanager
async def _savepoint(db: AsyncSession) -> AsyncIterator[None]:
    """Isolate optional L2 cache SQL in a SAVEPOINT so errors never abort the outer transaction."""
    if hasattr(db, "begin_nested"):
        async with db.begin_nested():
            yield
    else:
        yield


async def lookup_semantic_db(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    language: str,
    variant: str,
    fingerprint: str,
    query_embedding: list[float],
    extracted_service: str | None = None,
    threshold: float = 0.90,
) -> tuple[uuid.UUID, RagOutput] | None:
    if not query_embedding:
        return None
    try:
        now_dt = datetime.now(timezone.utc)
        req_service = _norm_service(extracted_service) or None
        distance_expr = SemanticAnswerCache.query_embedding.cosine_distance(query_embedding)
        stmt = (
            select(
                SemanticAnswerCache.id,
                SemanticAnswerCache.response_json,
                (1.0 - distance_expr).label("similarity"),
            )
            .where(
                SemanticAnswerCache.tenant_id == tenant_id,
                SemanticAnswerCache.language == language,
                SemanticAnswerCache.variant == variant,
                SemanticAnswerCache.chunk_fingerprint == fingerprint,
                SemanticAnswerCache.expires_at > now_dt,
            )
        )
        if req_service is None:
            stmt = stmt.where(SemanticAnswerCache.extracted_service.is_(None))
        else:
            stmt = stmt.where(SemanticAnswerCache.extracted_service == req_service)

        stmt = stmt.order_by(distance_expr.asc()).limit(1)
        async with _savepoint(db):
            row = (await db.execute(stmt)).first()
            if row is None:
                return None
            entry_id, response_json, similarity = row[0], row[1], float(row[2] or 0.0)
            if similarity < threshold:
                return None
            await db.execute(
                update(SemanticAnswerCache)
                .where(SemanticAnswerCache.id == entry_id)
                .values(
                    hit_count=SemanticAnswerCache.hit_count + 1,
                    last_hit_at=now_dt,
                )
            )
            return entry_id, RagOutput.model_validate_json(response_json)
    except Exception as exc:
        logger.debug("Semantic DB cache lookup skipped: %s", exc)
        return None


async def store_semantic_db(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    language: str,
    variant: str,
    fingerprint: str,
    normalized_query: str,
    query_embedding: list[float],
    output: RagOutput,
    extracted_service: str | None = None,
    ttl_days: int = 14,
) -> None:
    if not query_embedding:
        return
    try:
        now_dt = datetime.now(timezone.utc)
        req_service = _norm_service(extracted_service) or None
        entry = SemanticAnswerCache(
            tenant_id=tenant_id,
            language=language,
            variant=variant,
            chunk_fingerprint=fingerprint,
            extracted_service=req_service,
            normalized_query=normalized_query,
            query_embedding=list(query_embedding),
            response_json=output.model_dump_json(),
            expires_at=now_dt + timedelta(days=max(1, ttl_days)),
        )
        async with _savepoint(db):
            db.add(entry)
            await db.flush()
    except Exception as exc:
        logger.debug("Semantic DB cache store skipped: %s", exc)


async def evict_semantic_db(db: AsyncSession, entry_id: uuid.UUID | None) -> None:
    if entry_id is None:
        return
    try:
        async with _savepoint(db):
            await db.execute(delete(SemanticAnswerCache).where(SemanticAnswerCache.id == entry_id))
    except Exception as exc:
        logger.debug("Semantic DB cache eviction skipped: %s", exc)
