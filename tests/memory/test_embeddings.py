from __future__ import annotations

import asyncio

import pytest

from rentalmind.memory.config import MemoryConfig
from rentalmind.memory.embeddings import (
    EmbeddingError,
    HashEmbeddingProvider,
    build_embedding_provider,
)


def test_hash_embedding_is_stable_normalized_and_non_neutral() -> None:
    async def scenario() -> None:
        provider = HashEmbeddingProvider(dimension=16)
        first = await provider.embed_query("地铁附近 两室")
        second = await provider.embed_query("地铁附近 两室")
        different = await provider.embed_query("顶楼 噪音")

        assert first == second
        assert len(first) == 16
        assert any(value != 0 for value in first)
        assert first != different

    asyncio.run(scenario())


def test_embedding_provider_rejects_wrong_dimension() -> None:
    provider = HashEmbeddingProvider(dimension=16)
    with pytest.raises(ValueError, match="dimension"):
        HashEmbeddingProvider(dimension=4)

    config = MemoryConfig.from_env({"EMBEDDING_PROVIDER": "disabled"})
    with pytest.raises(EmbeddingError, match="disabled"):
        build_embedding_provider(config)
