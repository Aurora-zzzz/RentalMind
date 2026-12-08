"""Embedding providers used by semantic durable-memory retrieval.

The provider is deliberately behind a small async protocol.  Memory stores
own persistence and scope filtering; providers only turn text into validated
vectors.  This keeps model choice replaceable and makes provider failures a
Memory-layer degradation instead of a Runtime failure.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from .config import MemoryConfig


EmbeddingVector = tuple[float, ...]


class EmbeddingProvider(Protocol):
    """Provider-neutral asynchronous embedding contract."""

    @property
    def provider_name(self) -> str: ...

    @property
    def model_name(self) -> str: ...

    @property
    def version(self) -> str: ...

    @property
    def dimension(self) -> int: ...

    async def embed_documents(self, texts: Sequence[str]) -> tuple[EmbeddingVector, ...]: ...

    async def embed_query(self, text: str) -> EmbeddingVector: ...


class EmbeddingError(RuntimeError):
    """Raised when a provider cannot return a valid vector."""


def _validate_vector(vector: Sequence[Any], *, dimension: int, context: str) -> EmbeddingVector:
    if isinstance(vector, (str, bytes)):
        raise EmbeddingError(f"{context} returned a non-vector value")
    values: list[float] = []
    for value in vector:
        try:
            converted = float(value)
        except (TypeError, ValueError) as exc:
            raise EmbeddingError(f"{context} returned a non-numeric value") from exc
        if not math.isfinite(converted):
            raise EmbeddingError(f"{context} returned a non-finite value")
        values.append(converted)
    if len(values) != dimension:
        raise EmbeddingError(
            f"{context} dimension {len(values)} does not match configured dimension {dimension}"
        )
    return tuple(values)


def _normalize(values: list[float]) -> EmbeddingVector:
    norm = math.sqrt(sum(value * value for value in values))
    if norm == 0:
        return tuple(0.0 for _ in values)
    return tuple(value / norm for value in values)


_TOKEN_PATTERN = re.compile(r"[\u4e00-\u9fff]|[A-Za-z0-9_]+")


@dataclass(frozen=True, slots=True)
class HashEmbeddingProvider:
    """Deterministic lexical embedding used for offline and smoke tests.

    This is not a pretrained language model.  It provides stable, non-neutral
    vectors so the full Chroma query path is testable without downloading a
    model.  Production deployments can replace it with one of the HTTP or
    SentenceTransformers providers without changing the Memory contract.
    """

    dimension: int = 64
    provider_name: str = "hash"
    model_name: str = "hash-v1"
    version: str = "1"

    def __post_init__(self) -> None:
        if self.dimension < 8:
            raise ValueError("embedding dimension must be >= 8")

    def _encode(self, text: str) -> EmbeddingVector:
        tokens = _TOKEN_PATTERN.findall(text.lower())
        values = [0.0] * self.dimension
        if not tokens:
            return tuple(values)
        for token in tokens:
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=16).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if digest[4] & 1 else -1.0
            weight = 1.0 + (digest[5] / 255.0)
            values[index] += sign * weight
        return _normalize(values)

    def encode_sync(self, text: str) -> EmbeddingVector:
        """Expose deterministic offline encoding for synchronous bootstrap seeding."""

        return self._encode(text)

    async def embed_documents(self, texts: Sequence[str]) -> tuple[EmbeddingVector, ...]:
        return tuple(self._encode(str(text)) for text in texts)

    async def embed_query(self, text: str) -> EmbeddingVector:
        return self._encode(text)


class OpenAICompatibleEmbeddingProvider:
    """HTTP provider for `/embeddings` compatible services.

    The API key is only sent in the request header and is never included in
    exception text.  DeepSeek's chat endpoint is not assumed to be an
    embedding endpoint; this adapter is used only when an embedding URL is
    explicitly configured.
    """

    provider_name = "openai_compatible"
    version = "1"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model_name: str,
        dimension: int,
        timeout_seconds: float,
    ) -> None:
        if not base_url.strip():
            raise ValueError("embedding_base_url is required for openai_compatible provider")
        if not api_key.strip():
            raise ValueError("embedding_api_key is required for openai_compatible provider")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model_name = model_name
        self.dimension = dimension
        self.timeout_seconds = timeout_seconds

    def _request(self, texts: Sequence[str]) -> tuple[EmbeddingVector, ...]:
        payload = json.dumps({"model": self.model_name, "input": list(texts)}).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/embeddings",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # Do not include response bodies: providers occasionally echo
            # request headers or user content in error payloads.
            raise EmbeddingError(f"embedding provider returned HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise EmbeddingError("embedding provider connection failed") from exc
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, list) or len(data) != len(texts):
            raise EmbeddingError("embedding provider returned an invalid data array")
        ordered = sorted(data, key=lambda item: int(item.get("index", 0)))
        return tuple(
            _validate_vector(item.get("embedding", ()), dimension=self.dimension, context="embedding")
            for item in ordered
        )

    async def embed_documents(self, texts: Sequence[str]) -> tuple[EmbeddingVector, ...]:
        if not texts:
            return ()
        return await asyncio.to_thread(self._request, tuple(str(text) for text in texts))

    async def embed_query(self, text: str) -> EmbeddingVector:
        vectors = await self.embed_documents((text,))
        return vectors[0]


class SentenceTransformersEmbeddingProvider:
    """Optional local provider for BGE/SentenceTransformers model folders."""

    provider_name = "sentence_transformers"
    version = "1"

    def __init__(
        self,
        *,
        model_path: str,
        model_name: str,
        dimension: int,
    ) -> None:
        if not model_path.strip():
            raise ValueError("embedding_model_path is required for sentence_transformers provider")
        self.model_path = model_path
        self.model_name = model_name
        self.dimension = dimension
        self._model: Any | None = None

    def _load_model(self) -> Any:
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]
            except ImportError as exc:
                raise EmbeddingError(
                    "sentence_transformers provider requires the optional memory-embedding-local dependency"
                ) from exc
            self._model = SentenceTransformer(self.model_path)
        return self._model

    def _encode(self, texts: Sequence[str]) -> tuple[EmbeddingVector, ...]:
        model = self._load_model()
        encoded = model.encode(
            list(texts),
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return tuple(
            _validate_vector(vector, dimension=self.dimension, context="sentence_transformers")
            for vector in encoded
        )

    async def embed_documents(self, texts: Sequence[str]) -> tuple[EmbeddingVector, ...]:
        if not texts:
            return ()
        return await asyncio.to_thread(self._encode, tuple(str(text) for text in texts))

    async def embed_query(self, text: str) -> EmbeddingVector:
        vectors = await self.embed_documents((text,))
        return vectors[0]


def build_embedding_provider(config: MemoryConfig) -> EmbeddingProvider:
    """Build the configured provider without opening a backend connection."""

    if config.embedding_provider == "disabled":
        raise EmbeddingError("embedding provider is disabled")
    if config.embedding_provider == "hash":
        return HashEmbeddingProvider(
            dimension=config.embedding_dimension,
            model_name=config.embedding_model,
        )
    if config.embedding_provider == "openai_compatible":
        return OpenAICompatibleEmbeddingProvider(
            base_url=config.embedding_base_url,
            api_key=config.embedding_api_key,
            model_name=config.embedding_model,
            dimension=config.embedding_dimension,
            timeout_seconds=config.embedding_timeout_seconds,
        )
    if config.embedding_provider in {"sentence_transformers", "bge"}:
        return SentenceTransformersEmbeddingProvider(
            model_path=config.embedding_model_path,
            model_name=config.embedding_model,
            dimension=config.embedding_dimension,
        )
    raise EmbeddingError(f"unsupported embedding provider: {config.embedding_provider}")
