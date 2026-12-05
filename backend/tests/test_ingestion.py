"""Tests for Task 1.1: Knowledge Ingestion, Chunking, Embeddings & Tenant Isolation."""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.models import KnowledgeChunk
from app.services.embeddings import _l2_normalize, validate_embedding_dim
from app.services.ingestion import (
    chunk_text,
    html_to_text,
    ingest_text,
    search_knowledge_chunks,
)


def _fake_vec(seed: float = 0.1, dim: int = 768) -> list[float]:
    raw = [seed + (i % 7) * 0.01 for i in range(dim)]
    return _l2_normalize(raw)


def test_chunk_text_preserves_pricing_lines_and_overlaps() -> None:
    rate_card = "\n".join(
        [f"Service {i}: Consultation & Treatment - Rs. {500 + i * 100} (30 mins)" for i in range(25)]
    )
    chunks = chunk_text(rate_card, max_chars=300, overlap_chars=80)
    assert len(chunks) > 2
    for chunk in chunks:
        assert len(chunk) <= 300
    # Verify no price line was truncated mid-line
    assert "Service 0: Consultation & Treatment - Rs. 500 (30 mins)" in chunks[0]
    assert "Service 24: Consultation & Treatment - Rs. 2900 (30 mins)" in chunks[-1]


def test_chunk_text_empty_returns_empty_list() -> None:
    assert chunk_text("   \n\n  ") == []


def test_html_to_text_strips_scripts_and_styles() -> None:
    html = """
    <html>
      <head><title>Clinic</title><style>.hidden{display:none}</style></head>
      <body>
        <script>console.log('ignore me');</script>
        <h1>Smile Dental Clinic</h1>
        <p>Root Canal Treatment: Rs. 4500</p>
        <p>Teeth Whitening: Rs. 3000</p>
      </body>
    </html>
    """
    extracted = html_to_text(html)
    assert "ignore me" not in extracted
    assert "display:none" not in extracted
    assert "Smile Dental Clinic" in extracted
    assert "Root Canal Treatment: Rs. 4500" in extracted
    assert "Teeth Whitening: Rs. 3000" in extracted


def test_validate_embedding_dim_enforces_768() -> None:
    good = _fake_vec(dim=768)
    assert len(validate_embedding_dim(good, 768)) == 768

    with pytest.raises(ValueError, match="Expected embedding dimension 768"):
        validate_embedding_dim([0.1] * 512, 768)


@pytest.mark.asyncio
async def test_ingest_text_persists_tenant_scoped_768_dim_chunks() -> None:
    tenant_id = uuid.uuid4()
    added: list[KnowledgeChunk] = []

    mock_db = AsyncMock()
    mock_db.add = MagicMock(side_effect=lambda obj: added.append(obj))
    mock_db.commit = AsyncMock()
    mock_db.refresh = AsyncMock()

    async def fake_embed(items: list[str]) -> list[list[float]]:
        return [_fake_vec(seed=0.1 * (idx + 1), dim=768) for idx, _ in enumerate(items)]

    rows = await ingest_text(
        mock_db,
        tenant_id=tenant_id,
        text="Dental Scaling: Rs. 1200\nRoot Canal: Rs. 4500\nTimings: Mon-Sat 10 AM to 8 PM",
        source_type="manual",
        source_label="Rate Card v1",
        embed_fn=fake_embed,
    )

    assert len(rows) == 1
    assert len(added) == 1
    assert rows[0].tenant_id == tenant_id
    assert rows[0].source_type == "manual"
    assert len(rows[0].embedding) == 768
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_ingest_text_rejects_wrong_embedding_dimension() -> None:
    tenant_id = uuid.uuid4()
    mock_db = AsyncMock()

    async def bad_embed(items: list[str]) -> list[list[float]]:
        return [[0.5] * 384 for _ in items]

    with pytest.raises(ValueError, match="Expected embedding dimension 768"):
        await ingest_text(
            mock_db,
            tenant_id=tenant_id,
            text="Haircut: Rs. 500",
            source_type="manual",
            source_label="Salon Card",
            embed_fn=bad_embed,
        )


@pytest.mark.asyncio
async def test_search_knowledge_chunks_strictly_filters_by_tenant_id() -> None:
    tenant_a = uuid.uuid4()
    tenant_b = uuid.uuid4()

    captured_sql: list[str] = []
    captured_params: list[dict[str, object]] = []

    chunk_a = KnowledgeChunk(
        id=uuid.uuid4(),
        tenant_id=tenant_a,
        source_type="manual",
        source_label="Clinic A",
        content="Consultation: Rs. 500",
        metadata_={},
        embedding=_fake_vec(0.2, 768),
        is_active=True,
    )

    async def fake_execute(stmt: object) -> MagicMock:
        compiled = stmt.compile()  # type: ignore[attr-defined]
        captured_sql.append(str(compiled))
        captured_params.append(dict(compiled.params))
        res = MagicMock()
        res.all.return_value = [(chunk_a, 0.94)]
        return res

    mock_db = AsyncMock()
    mock_db.execute = AsyncMock(side_effect=fake_execute)

    results = await search_knowledge_chunks(
        mock_db,
        tenant_id=tenant_a,
        query_embedding=_fake_vec(0.2, 768),
        top_k=5,
    )

    assert len(results) == 1
    assert results[0][0].tenant_id == tenant_a
    assert results[0][0].tenant_id != tenant_b
    assert "knowledge_chunks.tenant_id" in captured_sql[0]
    assert "knowledge_chunks.is_active" in captured_sql[0]
    assert tenant_a in captured_params[0].values()
    assert tenant_b not in captured_params[0].values()
