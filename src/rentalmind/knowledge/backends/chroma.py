"""Chroma adapter for curated knowledge, isolated from Memory collections."""

from __future__ import annotations

import asyncio
import json
from dataclasses import fields
from collections.abc import Sequence
from typing import Any

from ...memory.backends.chroma_stores import _collection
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
        self.collection = _collection(self.config, client, collection,
                                      self.config.chroma_knowledge_collection + "_hybrid",
                                      self.embedding_provider, {"hnsw:space": "cosine"})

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

    async def query(self, *, query_embedding, top_k, domain="rental"):
        if top_k <= 0:
            return ()
        where = {"domain": domain} if domain else None
        result = await asyncio.to_thread(
            self.collection.query,
            query_embeddings=[list(query_embedding)],
            n_results=top_k,
            where=where,
        )
        ids, documents, metadata, distances = ((result.get(key) or [[]])[0]
                                               for key in ("ids", "documents", "metadatas", "distances"))
        return tuple((_chunk_from_metadata(key, text, meta), 1.0 - distance)
                     for key, text, meta, distance in zip(ids, documents, metadata, distances))


_FIELDS = {field.name for field in fields(KnowledgeChunk)} - {"chunk_id", "content", "metadata"}


def _metadata(chunk):
    return {name: getattr(chunk, name) or "" for name in _FIELDS} | {
        "metadata_json": json.dumps(chunk.metadata, ensure_ascii=False),
    }


def _chunk_from_metadata(chunk_id, content, metadata):
    attrs = {name: metadata[name] for name in _FIELDS & metadata.keys() if metadata[name]}
    try:
        extra = json.loads(metadata.get("metadata_json", "{}"))
    except (TypeError, ValueError):
        extra = {}
    return KnowledgeChunk(chunk_id=chunk_id, content=content, metadata=extra,
                          **({"doc_id": chunk_id, "title": chunk_id, "source": "unknown"} | attrs))
