"""Settings for the memory and knowledge stores."""

from __future__ import annotations

import os
from dataclasses import dataclass, fields
from math import isfinite
from typing import Mapping


@dataclass(frozen=True, slots=True)
class MemoryConfig:
    redis_url: str = "redis://localhost:6379/0"
    memory_namespace: str = "rentalmindpy"
    chroma_mode: str = "local"
    chroma_path: str = "./data/chroma"
    chroma_host: str = "localhost"
    chroma_port: int = 8000
    chroma_profile_collection: str = "rentalmindpy_profile_v2"
    chroma_episodic_collection: str = "rentalmindpy_episodic_v2"
    chroma_knowledge_collection: str = "rentalmindpy_knowledge_v1"
    embedding_provider: str = "hash"
    embedding_model: str = "hash-v1"
    embedding_model_path: str = ""
    embedding_base_url: str = ""
    embedding_api_key: str = ""
    embedding_dimension: int = 64
    embedding_timeout_seconds: float = 10.0
    working_ttl_seconds: int = 604800
    summary_ttl_seconds: int = 2592000
    working_max_items: int = 100
    working_compaction_threshold: int = 80
    working_keep_after_compaction: int = 20
    summary_max_chars: int = 800
    episodic_top_k: int = 5
    episodic_score_threshold: float | None = None
    read_timeout_seconds: float = 10.0
    write_timeout_seconds: float = 30.0
    llm_timeout_seconds: float = 30.0
    knowledge_score_threshold: float | None = None

    def __post_init__(self):
        if self.chroma_mode not in {"local", "remote", "disabled"}:
            raise ValueError("chroma_mode must be local, remote or disabled")
        if self.embedding_provider not in {"hash", "openai_compatible", "sentence_transformers", "bge", "disabled"}:
            raise ValueError("Invalid embedding_provider")
        if not 1 <= self.chroma_port <= 65535 or self.embedding_dimension < 8:
            raise ValueError("Invalid Chroma port or embedding dimension")
        for item in fields(self):
            value = getattr(self, item.name)
            if value is None:
                continue
            if isinstance(value, (float, int)):
                permits_zero = item.name.endswith("threshold") and item.name != "working_compaction_threshold"
                permits_zero |= item.name in {"working_keep_after_compaction", "episodic_top_k"}
                if not isfinite(value) or value < 0 or value == 0 and not permits_zero:
                    raise ValueError(f"Invalid {item.name}")
            elif item.default and not value.strip():
                raise ValueError(f"{item.name} must not be empty")

    def knowledge_threshold(self, provider_name: str) -> float:
        if self.knowledge_score_threshold is not None:
            return self.knowledge_score_threshold
        return 0.25 if provider_name == "hash" else 0.55

    def episodic_threshold(self, provider_name: str) -> float:
        if self.episodic_score_threshold is not None:
            return self.episodic_score_threshold
        return 0.0 if provider_name == "hash" else 0.45

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> MemoryConfig:
        env = os.environ if environ is None else environ
        config = {}
        for item in fields(cls):
            name = item.name.upper()
            if not name.startswith(("REDIS_", "MEMORY_", "CHROMA_", "EMBEDDING_", "KNOWLEDGE_")):
                name = "MEMORY_" + name
            if name in env and (isinstance(item.default, str) or env[name].strip()):
                value = float(env[name]) if item.default is None else type(item.default)(env[name])
                if isinstance(value, (int, float)) and value == 0 and item.default is not None and item.default > 0 and item.name not in {
                    "episodic_top_k", "working_keep_after_compaction", "knowledge_score_threshold",
                }:
                    raise ValueError(f"Invalid {name}")
                config[item.name] = value
        for name in ("embedding_provider", "chroma_mode"):
            if name in config:
                config[name] = config[name].lower()
        if config.get("embedding_provider") == "bge":
            config.setdefault("embedding_model", "bge-base-zh-v1.5")
            config.setdefault("embedding_dimension", 768)
        return cls(**config)
