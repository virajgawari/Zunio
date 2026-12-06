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
import re
import time
import uuid
from collections import OrderedDict
from collections.abc import Iterable

from app.agents.schemas import RagOutput, RetrievedChunk

CACHE_TTL_SECONDS = 7 * 24 * 3600
CACHE_MAX_ENTRIES = 2000
MIN_QUERY_CHARS = 8

_WS = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\sऀ-ॿ]", flags=re.UNICODE)

_store: OrderedDict[str, tuple[float, str]] = OrderedDict()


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
    return len(doomed)


def clear() -> None:
    _store.clear()
