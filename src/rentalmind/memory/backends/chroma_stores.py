"""Chroma adapters for Profile and Episodic Memory.

Chroma is optional at import time.  Tests and applications may inject a
compatible client/collection object, while real deployments can construct a
client from ``MemoryConfig``.
"""

from __future__ import annotations

import json
import asyncio
from dataclasses import replace
import urllib.request
from typing import Any

from ..config import MemoryConfig
from ..embeddings import EmbeddingProvider, build_embedding_provider
from ..models import (
    EpisodicEvent,
    EpisodicScope,
    MemoryQuery,
    MemoryQueryPlan,
    ProfileDocument,
)


def _chroma_client(config: MemoryConfig) -> Any:
    if config.chroma_mode == "disabled":
        raise RuntimeError("Chroma memory backend is disabled")
    try:
        import chromadb  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - depends on optional package
        raise RuntimeError(
            "Chroma memory backend requires the optional 'chromadb' dependency"
        ) from exc
    if config.chroma_mode == "remote":
        return chromadb.HttpClient(host=config.chroma_host, port=config.chroma_port)
    return chromadb.PersistentClient(path=config.chroma_path)


class _RestChromaCollection:
    """Use the Chroma 0.5 REST API without a native client dependency."""

    def __init__(self, *, host, port, name, timeout, embedding_provider, collection_metadata=None):
        self.base = f"http://{host}:{port}/api/v1"
        self.name, self.timeout = name, timeout
        self.embedding = embedding_provider
        self.metadata = collection_metadata or {}
        self.collection_id = None

    def _post(self, path, data):
        request = urllib.request.Request(self.base + path, json.dumps(data).encode(),
                                         {"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            content = response.read()
        return json.loads(content) if content else None

    def _collection(self):
        if self.collection_id is None:
            result = self._post("/collections", {
                "name": self.name, "get_or_create": True,
                "metadata": {**_metadata_embedding(self.embedding), **self.metadata},
            })
            if any((result.get("metadata") or {}).get(k) != v for k, v in self.metadata.items()):
                raise RuntimeError("Chroma collection metadata mismatch")
            if result.get("dimension") not in (None, self.embedding.dimension):
                raise RuntimeError("Chroma collection dimension mismatch")
            self.collection_id = result["id"]
        return self.collection_id

    def _operate(self, operation, **data):
        return self._post(f"/collections/{self._collection()}/{operation}",
                          {key: value for key, value in data.items() if value is not None})

    def get(self, **data):
        return self._operate("get", **data)

    def upsert(self, **data):
        return self._operate("upsert", **data)

    def query(self, **data):
        return self._operate("query", **data)

    def delete(self, **data):
        return self._operate("delete", **data)


def _collection(config, client, collection, name, embedding, metadata=None):
    if collection is not None:
        return collection
    if client is None and config.chroma_mode == "remote":
        return _RestChromaCollection(host=config.chroma_host, port=config.chroma_port, name=name,
                                     timeout=max(config.read_timeout_seconds, config.write_timeout_seconds),
                                     embedding_provider=embedding, collection_metadata=metadata)
    actual = client if client is not None else _chroma_client(config)
    return actual.get_or_create_collection(name, metadata=metadata) if metadata else actual.get_or_create_collection(name)


def _episodic_text(event: EpisodicEvent) -> str:
    return json.dumps(dict(event.payload), ensure_ascii=False) + " " + (event.reason or "")


def _metadata_embedding(provider: EmbeddingProvider) -> dict[str, Any]:
    return {
        "embedding_provider": provider.provider_name,
        "embedding_model": provider.model_name,
        "embedding_version": provider.version,
        "embedding_dimension": provider.dimension,
    }


def _where(filters):
    clauses = [{key: value} for key, value in filters.items() if value != ""]
    return clauses[0] if len(clauses) == 1 else {"$and": clauses} if clauses else None


class ChromaProfileStore:
    def __init__(self, *, config=None, client=None, collection=None, embedding_provider=None):
        self.config = config or MemoryConfig()
        self.embedding_provider = embedding_provider or build_embedding_provider(self.config)
        self.collection = _collection(self.config, client, collection, self.config.chroma_profile_collection + "_native",
                                      self.embedding_provider)

    @staticmethod
    def key(user_id: str) -> str:
        return f"profile:{user_id}"

    async def get(self, *, user_id: str) -> ProfileDocument | None:
        result = await asyncio.to_thread(self.collection.get, ids=[self.key(user_id)])
        documents = result.get("documents") or []
        if not documents or documents[0] is None:
            return None
        return ProfileDocument.from_dict(json.loads(documents[0]))

    async def upsert(self, profile: ProfileDocument) -> None:
        current = await self.get(user_id=profile.user_id)
        if current is not None and profile.version <= current.version:
            return
        document = json.dumps(profile.to_dict(), ensure_ascii=False)
        vectors = await self.embedding_provider.embed_documents((document,))
        metadata = {
            "user_id": profile.user_id,
            "version": profile.version,
            **_metadata_embedding(self.embedding_provider),
        }
        await asyncio.to_thread(
            self.collection.upsert,
            ids=[self.key(profile.user_id)],
            documents=[document],
            metadatas=[metadata],
            embeddings=[list(vectors[0])],
        )

    async def delete(self, *, user_id: str) -> None:
        await asyncio.to_thread(self.collection.delete, ids=[self.key(user_id)])


class ChromaEpisodicStore:
    def __init__(self, *, config=None, client=None, collection=None, embedding_provider=None):
        self.config = config or MemoryConfig()
        self.embedding_provider = embedding_provider or build_embedding_provider(self.config)
        self.collection = _collection(self.config, client, collection, self.config.chroma_episodic_collection + "_cosine",
                                      self.embedding_provider, {"hnsw:space": "cosine"})

    async def add(self, event: EpisodicEvent) -> None:
        document = json.dumps(event.to_dict(), ensure_ascii=False)
        fields = ("event_id", "user_id", "session_id", "event_type", "listing_id", "action")
        metadata = {field: getattr(event, field) for field in fields if getattr(event, field) is not None}
        metadata.update(status=event.status.value, **_metadata_embedding(self.embedding_provider))
        vectors = await self.embedding_provider.embed_documents((_episodic_text(event),))
        await asyncio.to_thread(
            self.collection.upsert,
            ids=[event.event_id],
            documents=[document],
            metadatas=[metadata],
            embeddings=[list(vectors[0])],
        )

    async def query(
        self,
        plan: MemoryQueryPlan,
        query: MemoryQuery,
    ) -> tuple[EpisodicEvent, ...]:
        if plan.episodic_scope is EpisodicScope.NONE or plan.max_episodic_items <= 0:
            return ()
        filters = {key: value for key, value in plan.filters.items() if key not in {"user_id", "session_id"}}
        filters.update(user_id=plan.user_id, status="active")
        if plan.episodic_scope is EpisodicScope.SESSION or plan.user_id == 'anonymous':
            filters["session_id"] = plan.session_id
        where = _where(filters)
        if query.query_text.strip():
            query_vector = await self.embedding_provider.embed_query(query.query_text)
            result = await asyncio.to_thread(
                self.collection.query,
                query_embeddings=[list(query_vector)],
                n_results=plan.max_episodic_items,
                where=where,
            )
            documents = (result.get("documents") or [[]])[0]
            distances = (result.get("distances") or [[]])[0]
            return tuple(replace(EpisodicEvent.from_dict(json.loads(doc)), score=1 - distance)
                         for doc, distance in zip(documents, distances)
                         if doc and 1 - distance >= self.config.episodic_threshold(self.embedding_provider.provider_name))
        result = await asyncio.to_thread(self.collection.get, where=where)
        records = [EpisodicEvent.from_dict(json.loads(row)) for row in result.get("documents") or () if row]
        return tuple(sorted(records, key=lambda row: row.created_at, reverse=True)[:plan.max_episodic_items])

    async def delete_user(self, *, user_id: str) -> None:
        result = await asyncio.to_thread(
            self.collection.get,
            where={"user_id": user_id},
        )
        ids = [str(item) for item in (result.get("ids") or []) if item]
        if ids:
            await asyncio.to_thread(self.collection.delete, ids=ids)
