"""One-time script to re-embed all knowledge_chunks using OpenAI text-embedding-3-small (768d)
and clear semantic_answer_cache so no Gemini vectors remain mixed in pgvector.

Usage (from backend/):
    python -m scripts.reembed_knowledge
"""

from __future__ import annotations

import asyncio

from sqlalchemy import delete, select

from app.core.db import dispose_engine, get_session_factory
from app.core.models import KnowledgeChunk, SemanticAnswerCache
from app.services.embeddings import EMBED_BATCH_SIZE, EmbeddingService


async def reembed_all() -> None:
    svc = EmbeddingService()
    if svc.provider != "openai" or svc.model != "text-embedding-3-small":
        raise RuntimeError(
            f"Expected EMBEDDING_PROVIDER=openai and model=text-embedding-3-small, "
            f"got provider={svc.provider!r}, model={svc.model!r}"
        )

    factory = get_session_factory()
    async with factory() as db:
        result = await db.execute(select(KnowledgeChunk).order_by(KnowledgeChunk.id))
        chunks = list(result.scalars().all())

        total = len(chunks)
        for start in range(0, total, EMBED_BATCH_SIZE):
            batch = chunks[start : start + EMBED_BATCH_SIZE]
            vectors = await svc.embed_texts(
                [c.content for c in batch], task_type="RETRIEVAL_DOCUMENT"
            )
            for chunk, vec in zip(batch, vectors, strict=True):
                chunk.embedding = vec

        del_res = await db.execute(delete(SemanticAnswerCache))
        cleared_cache = int(del_res.rowcount or 0)
        await db.commit()
    await dispose_engine()

    print(f"Re-embedded {total} knowledge_chunks; cleared {cleared_cache} semantic_answer_cache rows.")


if __name__ == "__main__":
    asyncio.run(reembed_all())
