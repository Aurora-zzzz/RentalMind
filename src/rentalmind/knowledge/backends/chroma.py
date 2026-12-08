"""Chroma adapter for curated knowledge, isolated from Memory collections."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from typing import Any

from ...memory.backends.chroma_stores import _RestChromaCollection, _chroma_client
from ...memory.config import MemoryConfig
from ...memory.embeddings import EmbeddingProvider, EmbeddingVector, build_embedding_provider
from ..models import KnowledgeChunk


class ChromaKnowledgeStore:
    def __init__(
        self,
        *,
        config: MemoryConfig | None = None,
        client: Any | None = None,
        collection: Any | None = None,
        embedding_provider: EmbeddingProvider | None = None,
    ) -> None:
        self.config = config or MemoryConfig()
        self.embedding_provider = embedding_provider or build_embedding_provider(self.config)
        if collection is not None:
            self.client = client
            self.collection = collection
        elif client is None and self.config.chroma_mode == "remote":
            self.client = None
            self.collection = _RestChromaCollection(
                host=self.config.chroma_host,
                port=self.config.chroma_port,
                name=self.config.chroma_knowledge_collection,
                timeout=max(self.config.read_timeout_seconds, self.config.write_timeout_seconds),
                embedding_provider=self.embedding_provider,
            )
        else:
            self.client = client if client is not None else _chroma_client(self.config)
            self.collection = self.client.get_or_create_collection(
                self.config.chroma_knowledge_collection
            )

    async def upsert(
        self,
        chunks: Sequence[KnowledgeChunk],
        embeddings: Sequence[EmbeddingVector],
    ) -> None:
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings must have the same length")
        if not chunks:
            return
        await asyncio.to_thread(
            self.collection.upsert,
            ids=[chunk.chunk_id for chunk in chunks],
            documents=[chunk.content for chunk in chunks],
            metadatas=[_metadata(chunk) for chunk in chunks],
            embeddings=[list(vector) for vector in embeddings],
        )

    async def query(
        self,
        *,
        query_embedding: EmbeddingVector,
        top_k: int,
        domain: str = "rental",
    ) -> tuple[tuple[KnowledgeChunk, float], ...]:
        if top_k <= 0:
            return ()
        where = {"domain": domain} if domain else None
        result = await asyncio.to_thread(
            self.collection.query,
            query_embeddings=[list(query_embedding)],
            n_results=top_k,
            where=where,
        )
        ids = (result.get("ids") or [[]])[0]
        documents = (result.get("documents") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        rows: list[tuple[KnowledgeChunk, float]] = []
        for index, (chunk_id, content) in enumerate(zip(ids, documents)):
            metadata = metadatas[index] if index < len(metadatas) else {}
            distance = float(distances[index]) if index < len(distances) else 0.0
            rows.append((_chunk_from_metadata(str(chunk_id), str(content), metadata), 1.0 - distance))
        return tuple(rows)


def _metadata(chunk: KnowledgeChunk) -> dict[str, Any]:
    return {
        "doc_id": chunk.doc_id,
        "title": chunk.title,
        "source": chunk.source,
        "source_type": chunk.source_type,
        "version": chunk.version,
        "effective_date": chunk.effective_date or "",
        "domain": chunk.domain,
        "metadata_json": json.dumps(chunk.metadata, ensure_ascii=False, sort_keys=True),
    }


def _chunk_from_metadata(chunk_id: str, content: str, metadata: dict[str, Any]) -> KnowledgeChunk:
    metadata_json = metadata.get("metadata_json", "{}")
    try:
        extra = json.loads(metadata_json) if isinstance(metadata_json, str) else {}
    except json.JSONDecodeError:
        extra = {}
    return KnowledgeChunk(
        chunk_id=chunk_id,
        doc_id=str(metadata.get("doc_id") or chunk_id),
        title=str(metadata.get("title") or "rental knowledge"),
        content=content,
        source=str(metadata.get("source") or "unknown"),
        source_type=str(metadata.get("source_type") or "curated"),
        version=str(metadata.get("version") or "1"),
        effective_date=str(metadata.get("effective_date") or "") or None,
        domain=str(metadata.get("domain") or "rental"),
        metadata=extra,
    )


__all__ = ["ChromaKnowledgeStore"]
