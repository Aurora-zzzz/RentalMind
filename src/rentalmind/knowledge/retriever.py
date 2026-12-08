"""Embedding-backed knowledge retrieval with explicit citation output."""

from __future__ import annotations

from ..memory.embeddings import EmbeddingProvider
from .contracts import KnowledgeStore
from .models import KnowledgeQuery, KnowledgeSearchResult


class KnowledgeRetriever:
    def __init__(
        self,
        store: KnowledgeStore,
        embedding_provider: EmbeddingProvider,
        *,
        score_threshold: float = 0.0,
    ) -> None:
        if score_threshold < 0:
            raise ValueError("score_threshold must not be negative")
        self.store = store
        self.embedding_provider = embedding_provider
        self.score_threshold = score_threshold

    async def search(self, query: KnowledgeQuery) -> tuple[KnowledgeSearchResult, ...]:
        text = str(query.query or "").strip()
        if not text:
            raise ValueError("query must not be empty")
        if query.top_k < 1 or query.top_k > 10:
            raise ValueError("top_k must be between 1 and 10")
        vector = await self.embedding_provider.embed_query(text)
        rows = await self.store.query(
            query_embedding=vector,
            top_k=query.top_k,
            domain=query.domain,
        )
        return tuple(
            KnowledgeSearchResult(
                chunk=chunk,
                score=score,
                citation=f"[{chunk.chunk_id}]",
            )
            for chunk, score in rows
            if score >= self.score_threshold
        )


__all__ = ["KnowledgeRetriever"]
