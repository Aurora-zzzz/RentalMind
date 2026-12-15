"""In-memory knowledge store used by tests and offline demos."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Sequence

from ..memory.embeddings import EmbeddingProvider, EmbeddingVector, cosine_similarity
from .contracts import KnowledgeStore
from .models import KnowledgeChunk


class InMemoryKnowledgeStore:
    """A deterministic vector store with the same boundary as Chroma."""

    def __init__(self, items: Iterable[tuple[KnowledgeChunk, EmbeddingVector]] = (), *,
                 seed_chunks: Sequence[KnowledgeChunk] = (), provider: EmbeddingProvider | None = None) -> None:
        self._items: dict[str, tuple[KnowledgeChunk, EmbeddingVector]] = {
            chunk.chunk_id: (chunk, tuple(vector)) for chunk, vector in items
        }

        self._seed_chunks = tuple(seed_chunks)
        self._provider = provider
        self._seed_lock = asyncio.Lock()

    async def seed(self) -> None:
        if not self._seed_chunks:
            return
        async with self._seed_lock:
            if self._seed_chunks:
                assert self._provider is not None
                vectors = await self._provider.embed_documents(tuple(chunk.content for chunk in self._seed_chunks))
                await self.upsert(self._seed_chunks, vectors)
                self._seed_chunks = ()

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
        await self.seed()
        candidates: list[tuple[KnowledgeChunk, float]] = []
        for chunk, vector in self._items.values():
            if domain and chunk.domain != domain:
                continue
            candidates.append((chunk, cosine_similarity(query_embedding, vector)))
        candidates.sort(key=lambda item: (-item[1], item[0].chunk_id))
        return tuple(candidates[:top_k])


__all__ = ["InMemoryKnowledgeStore", "KnowledgeStore"]
