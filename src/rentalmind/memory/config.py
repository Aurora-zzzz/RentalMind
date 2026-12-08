"""Configuration contract for later Redis/Chroma memory adapters."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping


_DEFAULT_REDIS_URL = "redis://localhost:6379/0"
_DEFAULT_MEMORY_NAMESPACE = "rentalmindpy"
_DEFAULT_CHROMA_MODE = "local"
_DEFAULT_CHROMA_PATH = "./data/chroma"
_DEFAULT_CHROMA_HOST = "localhost"
_DEFAULT_CHROMA_PORT = 8000
_DEFAULT_CHROMA_PROFILE_COLLECTION = "rentalmindpy_profile_v2"
_DEFAULT_CHROMA_EPISODIC_COLLECTION = "rentalmindpy_episodic_v2"
_DEFAULT_CHROMA_KNOWLEDGE_COLLECTION = "rentalmindpy_knowledge_v1"
_DEFAULT_EMBEDDING_PROVIDER = "hash"
_DEFAULT_EMBEDDING_MODEL = "hash-v1"
_DEFAULT_BGE_MODEL = "bge-base-zh-v1.5"
_DEFAULT_BGE_DIMENSION = 768
_DEFAULT_EMBEDDING_DIMENSION = 64
_DEFAULT_EMBEDDING_TIMEOUT_SECONDS = 10.0
_DEFAULT_WORKING_TTL_SECONDS = 7 * 24 * 3600
_DEFAULT_SUMMARY_TTL_SECONDS = 30 * 24 * 3600
_DEFAULT_WORKING_MAX_ITEMS = 100
_DEFAULT_WORKING_COMPACTION_THRESHOLD = 80
_DEFAULT_WORKING_KEEP_AFTER_COMPACTION = 20
_DEFAULT_SUMMARY_MAX_CHARS = 800
_DEFAULT_EPISODIC_TOP_K = 5
_DEFAULT_EPISODIC_SCORE_THRESHOLD = 0.0
# Remote Chroma writes may perform the first local BGE model load.  A two
# second budget cancelled that legitimate cold start and made the first
# durable-memory write look like a backend failure.  Keep the limits bounded,
# but allow one cold embedding load; deployments can still lower/raise them
# explicitly through MEMORY_*_TIMEOUT_SECONDS.
_DEFAULT_READ_TIMEOUT_SECONDS = 10.0
_DEFAULT_WRITE_TIMEOUT_SECONDS = 10.0
_DEFAULT_LLM_TIMEOUT_SECONDS = 30.0
_DEFAULT_LISTING_DECISION_TTL_SECONDS = 30 * 24 * 3600
_DEFAULT_KNOWLEDGE_SCORE_THRESHOLD = 0.15


def _int_env(values: Mapping[str, str], key: str, default: int, *, minimum: int = 0) -> int:
    raw = values.get(key)
    if raw is None or raw.strip() == "":
        return default
    value = int(raw)
    if value < minimum:
        raise ValueError(f"{key} must be >= {minimum}")
    return value


def _float_env(values: Mapping[str, str], key: str, default: float, *, minimum: float = 0.0) -> float:
    raw = values.get(key)
    if raw is None or raw.strip() == "":
        return default
    value = float(raw)
    if value < minimum:
        raise ValueError(f"{key} must be >= {minimum}")
    return value


@dataclass(frozen=True, slots=True)
class MemoryConfig:
    """All memory settings in one immutable object.

    Configuration is provider-neutral.  Creating this object never opens a
    Redis or Chroma connection; adapters connect only when explicitly built.
    """

    redis_url: str = _DEFAULT_REDIS_URL
    memory_namespace: str = _DEFAULT_MEMORY_NAMESPACE
    chroma_mode: str = _DEFAULT_CHROMA_MODE
    chroma_path: str = _DEFAULT_CHROMA_PATH
    chroma_host: str = _DEFAULT_CHROMA_HOST
    chroma_port: int = _DEFAULT_CHROMA_PORT
    chroma_profile_collection: str = _DEFAULT_CHROMA_PROFILE_COLLECTION
    chroma_episodic_collection: str = _DEFAULT_CHROMA_EPISODIC_COLLECTION
    chroma_knowledge_collection: str = _DEFAULT_CHROMA_KNOWLEDGE_COLLECTION
    embedding_provider: str = _DEFAULT_EMBEDDING_PROVIDER
    embedding_model: str = _DEFAULT_EMBEDDING_MODEL
    embedding_model_path: str = ""
    embedding_base_url: str = ""
    embedding_api_key: str = ""
    embedding_dimension: int = _DEFAULT_EMBEDDING_DIMENSION
    embedding_timeout_seconds: float = _DEFAULT_EMBEDDING_TIMEOUT_SECONDS
    working_ttl_seconds: int = _DEFAULT_WORKING_TTL_SECONDS
    summary_ttl_seconds: int = _DEFAULT_SUMMARY_TTL_SECONDS
    working_max_items: int = _DEFAULT_WORKING_MAX_ITEMS
    working_compaction_threshold: int = _DEFAULT_WORKING_COMPACTION_THRESHOLD
    working_keep_after_compaction: int = _DEFAULT_WORKING_KEEP_AFTER_COMPACTION
    summary_max_chars: int = _DEFAULT_SUMMARY_MAX_CHARS
    episodic_top_k: int = _DEFAULT_EPISODIC_TOP_K
    episodic_score_threshold: float = _DEFAULT_EPISODIC_SCORE_THRESHOLD
    read_timeout_seconds: float = _DEFAULT_READ_TIMEOUT_SECONDS
    write_timeout_seconds: float = _DEFAULT_WRITE_TIMEOUT_SECONDS
    llm_timeout_seconds: float = _DEFAULT_LLM_TIMEOUT_SECONDS
    listing_decision_ttl_seconds: int = _DEFAULT_LISTING_DECISION_TTL_SECONDS
    knowledge_score_threshold: float = _DEFAULT_KNOWLEDGE_SCORE_THRESHOLD

    def __post_init__(self) -> None:
        if not self.redis_url.strip():
            raise ValueError("redis_url must not be empty")
        if not self.memory_namespace.strip():
            raise ValueError("memory_namespace must not be empty")
        if self.chroma_mode not in {"local", "remote", "disabled"}:
            raise ValueError("chroma_mode must be local, remote or disabled")
        if self.chroma_port <= 0 or self.chroma_port > 65535:
            raise ValueError("chroma_port must be a valid TCP port")
        if (
            not self.chroma_profile_collection.strip()
            or not self.chroma_episodic_collection.strip()
            or not self.chroma_knowledge_collection.strip()
        ):
            raise ValueError("Chroma collection names must not be empty")
        if self.embedding_provider not in {
            "hash",
            "openai_compatible",
            "sentence_transformers",
            "bge",
            "disabled",
        }:
            raise ValueError(
                "embedding_provider must be hash, openai_compatible, sentence_transformers, bge or disabled"
            )
        if not self.embedding_model.strip():
            raise ValueError("embedding_model must not be empty")
        if self.embedding_dimension < 8:
            raise ValueError("embedding_dimension must be >= 8")
        if self.embedding_timeout_seconds <= 0:
            raise ValueError("embedding_timeout_seconds must be positive")
        if self.working_ttl_seconds <= 0 or self.summary_ttl_seconds <= 0:
            raise ValueError("memory TTLs must be positive")
        if self.working_max_items <= 0:
            raise ValueError("working_max_items must be positive")
        if self.working_compaction_threshold <= 0:
            raise ValueError("working_compaction_threshold must be positive")
        if self.working_keep_after_compaction < 0:
            raise ValueError("working_keep_after_compaction must not be negative")
        if self.summary_max_chars <= 0:
            raise ValueError("summary_max_chars must be positive")
        if self.episodic_top_k < 0 or self.episodic_score_threshold < 0:
            raise ValueError("episodic limits must not be negative")
        if self.read_timeout_seconds <= 0 or self.write_timeout_seconds <= 0:
            raise ValueError("memory operation timeouts must be positive")
        if self.llm_timeout_seconds <= 0:
            raise ValueError("memory LLM timeout must be positive")
        if self.listing_decision_ttl_seconds <= 0:
            raise ValueError("listing_decision_ttl_seconds must be positive")
        if self.knowledge_score_threshold < 0:
            raise ValueError("knowledge_score_threshold must not be negative")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "MemoryConfig":
        values = os.environ if environ is None else environ
        embedding_provider = values.get(
            "EMBEDDING_PROVIDER",
            _DEFAULT_EMBEDDING_PROVIDER,
        ).lower()
        embedding_is_bge = embedding_provider == "bge"
        return cls(
            redis_url=values.get("REDIS_URL", _DEFAULT_REDIS_URL),
            memory_namespace=values.get("MEMORY_NAMESPACE", _DEFAULT_MEMORY_NAMESPACE),
            chroma_mode=values.get("CHROMA_MODE", _DEFAULT_CHROMA_MODE).lower(),
            chroma_path=values.get("CHROMA_PATH", _DEFAULT_CHROMA_PATH),
            chroma_host=values.get("CHROMA_HOST", _DEFAULT_CHROMA_HOST),
            chroma_port=_int_env(values, "CHROMA_PORT", _DEFAULT_CHROMA_PORT, minimum=1),
            chroma_profile_collection=values.get(
                "CHROMA_PROFILE_COLLECTION",
                _DEFAULT_CHROMA_PROFILE_COLLECTION,
            ),
            chroma_episodic_collection=values.get(
                "CHROMA_EPISODIC_COLLECTION",
                _DEFAULT_CHROMA_EPISODIC_COLLECTION,
            ),
            chroma_knowledge_collection=values.get(
                "CHROMA_KNOWLEDGE_COLLECTION",
                _DEFAULT_CHROMA_KNOWLEDGE_COLLECTION,
            ),
            embedding_provider=values.get(
                "EMBEDDING_PROVIDER",
                _DEFAULT_EMBEDDING_PROVIDER,
            ).lower(),
            embedding_model=values.get(
                "EMBEDDING_MODEL",
                _DEFAULT_BGE_MODEL if embedding_is_bge else _DEFAULT_EMBEDDING_MODEL,
            ),
            embedding_model_path=values.get("EMBEDDING_MODEL_PATH", ""),
            embedding_base_url=values.get("EMBEDDING_BASE_URL", ""),
            embedding_api_key=values.get("EMBEDDING_API_KEY", ""),
            embedding_dimension=_int_env(
                values,
                "EMBEDDING_DIMENSION",
                _DEFAULT_BGE_DIMENSION if embedding_is_bge else _DEFAULT_EMBEDDING_DIMENSION,
                minimum=8,
            ),
            embedding_timeout_seconds=_float_env(
                values,
                "EMBEDDING_TIMEOUT_SECONDS",
                _DEFAULT_EMBEDDING_TIMEOUT_SECONDS,
                minimum=0.001,
            ),
            working_ttl_seconds=_int_env(
                values, "MEMORY_WORKING_TTL_SECONDS", _DEFAULT_WORKING_TTL_SECONDS, minimum=1
            ),
            summary_ttl_seconds=_int_env(
                values, "MEMORY_SUMMARY_TTL_SECONDS", _DEFAULT_SUMMARY_TTL_SECONDS, minimum=1
            ),
            working_max_items=_int_env(
                values, "MEMORY_WORKING_MAX_ITEMS", _DEFAULT_WORKING_MAX_ITEMS, minimum=1
            ),
            working_compaction_threshold=_int_env(
                values,
                "MEMORY_WORKING_COMPACTION_THRESHOLD",
                _DEFAULT_WORKING_COMPACTION_THRESHOLD,
                minimum=1,
            ),
            working_keep_after_compaction=_int_env(
                values,
                "MEMORY_WORKING_KEEP_AFTER_COMPACTION",
                _DEFAULT_WORKING_KEEP_AFTER_COMPACTION,
                minimum=0,
            ),
            summary_max_chars=_int_env(
                values, "MEMORY_SUMMARY_MAX_CHARS", _DEFAULT_SUMMARY_MAX_CHARS, minimum=1
            ),
            episodic_top_k=_int_env(
                values, "MEMORY_EPISODIC_TOP_K", _DEFAULT_EPISODIC_TOP_K, minimum=0
            ),
            episodic_score_threshold=_float_env(
                values, "MEMORY_EPISODIC_SCORE_THRESHOLD", _DEFAULT_EPISODIC_SCORE_THRESHOLD, minimum=0.0
            ),
            read_timeout_seconds=_float_env(
                values, "MEMORY_READ_TIMEOUT_SECONDS", _DEFAULT_READ_TIMEOUT_SECONDS, minimum=0.001
            ),
            write_timeout_seconds=_float_env(
                values, "MEMORY_WRITE_TIMEOUT_SECONDS", _DEFAULT_WRITE_TIMEOUT_SECONDS, minimum=0.001
            ),
            llm_timeout_seconds=_float_env(
                values, "MEMORY_LLM_TIMEOUT_SECONDS", _DEFAULT_LLM_TIMEOUT_SECONDS, minimum=0.001
            ),
            listing_decision_ttl_seconds=_int_env(
                values,
                "LISTING_DECISION_TTL_SECONDS",
                _DEFAULT_LISTING_DECISION_TTL_SECONDS,
                minimum=1,
            ),
            knowledge_score_threshold=_float_env(
                values,
                "KNOWLEDGE_SCORE_THRESHOLD",
                _DEFAULT_KNOWLEDGE_SCORE_THRESHOLD,
                minimum=0.0,
            ),
        )
