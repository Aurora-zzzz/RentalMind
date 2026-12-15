from __future__ import annotations

import pytest

from rentalmind.memory.config import MemoryConfig


def test_memory_config_reads_environment_without_connecting_to_backends() -> None:
    config = MemoryConfig.from_env(
        {
            "REDIS_URL": "redis://example:6379/2",
            "MEMORY_NAMESPACE": "test-memory",
            "CHROMA_MODE": "remote",
            "CHROMA_HOST": "chroma.example",
            "CHROMA_PORT": "9000",
            "CHROMA_PROFILE_COLLECTION": "test_profile",
            "CHROMA_EPISODIC_COLLECTION": "test_episodic",
            "EMBEDDING_PROVIDER": "hash",
            "EMBEDDING_MODEL": "test-hash",
            "EMBEDDING_DIMENSION": "16",
            "MEMORY_WORKING_MAX_ITEMS": "12",
            "MEMORY_EPISODIC_TOP_K": "3",
        }
    )

    assert config.redis_url == "redis://example:6379/2"
    assert config.memory_namespace == "test-memory"
    assert config.chroma_mode == "remote"
    assert config.chroma_port == 9000
    assert config.chroma_profile_collection == "test_profile"
    assert config.chroma_episodic_collection == "test_episodic"
    assert config.embedding_provider == "hash"
    assert config.embedding_model == "test-hash"
    assert config.embedding_dimension == 16
    assert config.working_max_items == 12
    assert config.episodic_top_k == 3


def test_memory_config_rejects_invalid_backend_mode_and_limits() -> None:
    with pytest.raises(ValueError, match="chroma_mode"):
        MemoryConfig(chroma_mode="unknown")

    with pytest.raises(ValueError, match="working_max_items"):
        MemoryConfig(working_max_items=0)

    with pytest.raises(ValueError, match="MEMORY_WORKING_MAX_ITEMS"):
        MemoryConfig.from_env({"MEMORY_WORKING_MAX_ITEMS": "0"})


def test_memory_config_keeps_legacy_bge_label_compatible() -> None:
    config = MemoryConfig.from_env(
        {
            "EMBEDDING_PROVIDER": "bge",
            "EMBEDDING_MODEL_PATH": "./models/bge-base-zh-v1.5",
        }
    )

    assert config.embedding_provider == "bge"
    assert config.embedding_model == "bge-base-zh-v1.5"
    assert config.embedding_dimension == 768


def test_episodic_threshold_distinguishes_default_from_explicit_zero():
    defaults = MemoryConfig.from_env({})
    assert defaults.episodic_threshold("hash") == 0.0
    assert defaults.episodic_threshold("bge") == 0.45
    explicit = MemoryConfig.from_env({"MEMORY_EPISODIC_SCORE_THRESHOLD": "0.0"})
    assert explicit.episodic_threshold("bge") == 0.0
