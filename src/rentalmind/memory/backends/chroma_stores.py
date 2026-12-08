"""Chroma adapters for Profile and Episodic Memory.

Chroma is optional at import time.  Tests and applications may inject a
compatible client/collection object, while real deployments can construct a
client from ``MemoryConfig``.
"""

from __future__ import annotations

import json
import asyncio
import urllib.error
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
    """Small Chroma 0.5 REST adapter used for the remote deployment.

    The existing ``rentalmind-chromadb`` container is 0.5.x.  Keeping this
    adapter deliberately narrow avoids coupling the host process to a local
    Chroma native client (and its optional ONNX/HNSW binaries) just to use the
    HTTP service.  The object exposes the subset of the collection API used by
    the memory stores, so injected test collections remain unchanged.
    """

    def __init__(
        self,
        *,
        host: str,
        port: int,
        name: str,
        timeout: float,
        embedding_provider: EmbeddingProvider,
    ) -> None:
        self.base_url = f"http://{host}:{port}/api/v1"
        self.name = name
        self.timeout = timeout
        self.embedding_provider = embedding_provider
        self.collection_id = self._ensure_collection()

    def _request(self, path: str, *, method: str = "POST", body: dict[str, Any] | None = None) -> Any:
        payload = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=payload,
            headers={"Content-Type": "application/json"},
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Chroma HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Chroma connection failed: {exc.reason}") from exc
        if not raw:
            return None
        return json.loads(raw.decode("utf-8"))

    def _ensure_collection(self) -> str:
        result = self._request(
            "/collections",
            body={
                "name": self.name,
                "get_or_create": True,
                "metadata": _metadata_embedding(self.embedding_provider),
            },
        )
        existing_dimension = result.get("dimension")
        if existing_dimension is not None and int(existing_dimension) != self.embedding_provider.dimension:
            raise RuntimeError(
                f"Chroma collection {self.name} has dimension {existing_dimension}; "
                f"configured provider has dimension {self.embedding_provider.dimension}. "
                "Use a new versioned collection name."
            )
        return str(result["id"])

    def get(
        self,
        *,
        ids: list[str] | None = None,
        where: dict[str, Any] | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if ids is not None:
            body["ids"] = ids
        if where is not None:
            body["where"] = where
        if limit is not None:
            body["limit"] = limit
        return self._request(f"/collections/{self.collection_id}/get", body=body)

    def upsert(
        self,
        *,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict[str, Any]],
        embeddings: list[list[float]] | None = None,
    ) -> None:
        if embeddings is None:
            raise RuntimeError("semantic Chroma upsert requires embeddings")
        self._request(
            f"/collections/{self.collection_id}/upsert",
            body={
                "ids": ids,
                "documents": documents,
                "metadatas": metadatas,
                "embeddings": embeddings,
            },
        )

    def delete(self, *, ids: list[str]) -> None:
        self._request(f"/collections/{self.collection_id}/delete", body={"ids": ids})

    def query(
        self,
        *,
        query_embeddings: list[list[float]],
        n_results: int,
        where: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "query_embeddings": query_embeddings,
            "n_results": n_results,
        }
        if where is not None:
            body["where"] = where
        return self._request(f"/collections/{self.collection_id}/query", body=body)


def _rest_collection(
    config: MemoryConfig,
    name: str,
    embedding_provider: EmbeddingProvider,
) -> _RestChromaCollection:
    return _RestChromaCollection(
        host=config.chroma_host,
        port=config.chroma_port,
        name=name,
        timeout=max(config.read_timeout_seconds, config.write_timeout_seconds),
        embedding_provider=embedding_provider,
    )


def _profile_text(profile: ProfileDocument) -> str:
    return json.dumps(profile.to_dict(), ensure_ascii=False, sort_keys=True)


def _episodic_text(event: EpisodicEvent) -> str:
    return json.dumps(event.to_dict(), ensure_ascii=False, sort_keys=True)


def _metadata_embedding(provider: EmbeddingProvider) -> dict[str, Any]:
    return {
        "embedding_provider": provider.provider_name,
        "embedding_model": provider.model_name,
        "embedding_version": provider.version,
        "embedding_dimension": provider.dimension,
    }


def _where(filters: dict[str, str]) -> dict[str, Any] | None:
    clauses = [{key: value} for key, value in filters.items() if value != ""]
    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


class ChromaProfileStore:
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
            self.collection = _rest_collection(
                self.config,
                self.config.chroma_profile_collection,
                self.embedding_provider,
            )
        else:
            self.client = client if client is not None else _chroma_client(self.config)
            self.collection = self.client.get_or_create_collection(
                self.config.chroma_profile_collection
            )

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
        vectors = await self.embedding_provider.embed_documents((_profile_text(profile),))
        metadata = {
            "user_id": profile.user_id,
            "version": profile.version,
            "status": profile.status.value,
            **_metadata_embedding(self.embedding_provider),
        }
        await asyncio.to_thread(
            self.collection.upsert,
            ids=[self.key(profile.user_id)],
            documents=[json.dumps(profile.to_dict(), ensure_ascii=False)],
            metadatas=[metadata],
            embeddings=[list(vectors[0])],
        )

    async def delete(self, *, user_id: str) -> None:
        await asyncio.to_thread(self.collection.delete, ids=[self.key(user_id)])


class ChromaEpisodicStore:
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
            self.collection = _rest_collection(
                self.config,
                self.config.chroma_episodic_collection,
                self.embedding_provider,
            )
        else:
            self.client = client if client is not None else _chroma_client(self.config)
            self.collection = self.client.get_or_create_collection(
                self.config.chroma_episodic_collection
            )

    async def add(self, event: EpisodicEvent) -> None:
        document = json.dumps(event.to_dict(), ensure_ascii=False)
        metadata = {
            "event_id": event.event_id,
            "user_id": event.user_id,
            "session_id": event.session_id,
            "event_type": event.event_type,
            "status": event.status.value,
            **_metadata_embedding(self.embedding_provider),
        }
        if event.listing_id is not None:
            metadata["listing_id"] = event.listing_id
        if event.action is not None:
            metadata["action"] = event.action
        # Upsert makes a source event idempotent.  Chroma collections support
        # this method in the versions targeted by the project.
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
        # Caller-provided filters can narrow a query but can never replace the
        # mandatory user boundary.  This prevents cross-user recall through a
        # crafted ``filters`` mapping.
        filters = {
            key: value
            for key, value in plan.filters.items()
            if key not in {"user_id", "session_id"}
        }
        filters["user_id"] = plan.user_id
        filters["status"] = "active"
        if plan.episodic_scope is EpisodicScope.SESSION:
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
            if distances and self.config.episodic_score_threshold > 0:
                documents = [
                    document
                    for document, distance in zip(documents, distances)
                    if float(distance) <= self.config.episodic_score_threshold
                ]
        else:
            result = await asyncio.to_thread(
                self.collection.get,
                where=where,
                limit=plan.max_episodic_items,
            )
            documents = result.get("documents") or []
        return tuple(EpisodicEvent.from_dict(json.loads(document)) for document in documents if document)

    async def delete_user(self, *, user_id: str) -> None:
        result = await asyncio.to_thread(
            self.collection.get,
            where={"user_id": user_id},
        )
        ids = [str(item) for item in (result.get("ids") or []) if item]
        if ids:
            await asyncio.to_thread(self.collection.delete, ids=ids)
