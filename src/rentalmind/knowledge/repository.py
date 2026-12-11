"""In-memory knowledge store used by tests and offline demos."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from ..memory.embeddings import EmbeddingVector, cosine_similarity
from .contracts import KnowledgeStore
from .models import KnowledgeChunk


class InMemoryKnowledgeStore:
    """A deterministic vector store with the same boundary as Chroma."""

    def __init__(self, items: Iterable[tuple[KnowledgeChunk, EmbeddingVector]] = ()) -> None:
        self._items: dict[str, tuple[KnowledgeChunk, EmbeddingVector]] = {
            chunk.chunk_id: (chunk, tuple(vector)) for chunk, vector in items
        }

    async def upsert(
        self,
        chunks: Sequence[KnowledgeChunk],
        embeddings: Sequence[EmbeddingVector],
    ) -> None:
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings must have the same length")
        for chunk, vector in zip(chunks, embeddings):
            self._items[chunk.chunk_id] = (chunk, tuple(vector))

    async def query(
        self,
        *,
        query_embedding: EmbeddingVector,
        top_k: int,
        domain: str = "rental",
    ) -> tuple[tuple[KnowledgeChunk, float], ...]:
        if top_k <= 0:
            return ()
        candidates: list[tuple[KnowledgeChunk, float]] = []
        for chunk, vector in self._items.values():
            if domain and chunk.domain != domain:
                continue
            candidates.append((chunk, cosine_similarity(query_embedding, vector)))
        candidates.sort(key=lambda item: (-item[1], item[0].chunk_id))
        return tuple(candidates[:top_k])


__all__ = ["InMemoryKnowledgeStore", "KnowledgeStore"]
