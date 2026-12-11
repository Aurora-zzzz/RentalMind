"""Storage protocol for the read-mostly rental knowledge corpus."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from ..memory.embeddings import EmbeddingVector
from .models import KnowledgeChunk


class KnowledgeStore(Protocol):
    async def upsert(
        self,
        chunks: Sequence[KnowledgeChunk],
        embeddings: Sequence[EmbeddingVector],
    ) -> None:
        ...

    async def query(
        self,
        *,
        query_embedding: EmbeddingVector,
        top_k: int,
        domain: str = "rental",
    ) -> tuple[tuple[KnowledgeChunk, float], ...]:
        ...


__all__ = ["KnowledgeStore"]
