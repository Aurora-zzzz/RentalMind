"""In-memory knowledge store used by tests and offline demos."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

from ..memory.embeddings import EmbeddingVector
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
            candidates.append((chunk, _cosine(query_embedding, vector)))
        candidates.sort(key=lambda item: (-item[1], item[0].chunk_id))
        return tuple(candidates[:top_k])


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or not left or not right:
        return 0.0
    numerator = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return numerator / (left_norm * right_norm)


__all__ = ["InMemoryKnowledgeStore", "KnowledgeStore"]
