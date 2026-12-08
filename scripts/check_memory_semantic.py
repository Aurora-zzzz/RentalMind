"""Opt-in stage 5E semantic-memory smoke test against existing containers.

The test uses the deterministic hash provider by default so it is repeatable
without downloading a model.  The Chroma path is nevertheless real: vectors
are generated, persisted, queried, filtered and then removed.  Set the
embedding environment variables to use a real provider in an application.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from uuid import uuid4

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from check_memory_integration import _host_redis_url, _read_dotenv  # noqa: E402
from rentalmind.memory.backends.chroma_stores import ChromaEpisodicStore, ChromaProfileStore  # noqa: E402
from rentalmind.memory.config import MemoryConfig  # noqa: E402
from rentalmind.memory.embeddings import build_embedding_provider  # noqa: E402
from rentalmind.memory.models import (  # noqa: E402
    EpisodicEvent,
    EpisodicScope,
    MemoryQuery,
    MemoryQueryPlan,
)


def build_config() -> MemoryConfig:
    container_mode = os.getenv("RENTALMIND_CONTAINER_MODE") == "1"
    values = _read_dotenv(PROJECT_ROOT / ".env")
    values.update(
        {
            key: value
            for key, value in os.environ.items()
            if key in values
            or key.startswith(("MEMORY_", "CHROMA_", "EMBEDDING_", "REDIS_", "RENTALMIND_"))
        }
    )
    raw_redis_url = values.get("REDIS_URL", "redis://127.0.0.1:16379/1")
    values["REDIS_URL"] = raw_redis_url if container_mode else _host_redis_url(raw_redis_url)
    values["CHROMA_MODE"] = "remote"
    if container_mode:
        values["CHROMA_HOST"] = os.getenv("CHROMA_HOST", values.get("CHROMA_HOST", "chromadb"))
        values["CHROMA_PORT"] = os.getenv("CHROMA_PORT", values.get("CHROMA_PORT", "8000"))
    else:
        values["CHROMA_HOST"] = "127.0.0.1"
        values["CHROMA_PORT"] = "18001"
    values["CHROMA_PROFILE_COLLECTION"] = os.getenv(
        "RENTALMIND_INTEGRATION_PROFILE_COLLECTION", "rentalmindpy_it_profile_v2"
    )
    values["CHROMA_EPISODIC_COLLECTION"] = os.getenv(
        "RENTALMIND_INTEGRATION_EPISODIC_COLLECTION", "rentalmindpy_it_episodic_v2"
    )
    # Existing RentalMind environments may expose the old ``bge`` label.  The
    # smoke test stays self-contained unless a supported 5E provider is
    # explicitly selected through RENTALMIND_TEST_EMBEDDING_PROVIDER.
    provider = os.environ.get("RENTALMIND_TEST_EMBEDDING_PROVIDER", "hash").lower()
    if provider not in {"hash", "openai_compatible", "sentence_transformers"}:
        provider = "hash"
    values["EMBEDDING_PROVIDER"] = provider
    if provider == "hash":
        values["EMBEDDING_MODEL"] = "hash-v1"
        values["EMBEDDING_DIMENSION"] = "64"
    else:
        values.setdefault("EMBEDDING_MODEL", "hash-v1")
        values.setdefault("EMBEDDING_DIMENSION", "64")
    return MemoryConfig.from_env(values)


async def smoke() -> None:
    try:
        import redis.asyncio as redis  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("stage 5E smoke requires the 'redis' dependency") from exc

    config = build_config()
    provider = build_embedding_provider(config)
    profile = ChromaProfileStore(config=config, embedding_provider=provider)
    episodic = ChromaEpisodicStore(config=config, embedding_provider=provider)
    redis_client = redis.from_url(config.redis_url, decode_responses=True)

    suffix = uuid4().hex[:12]
    user_id = f"stage5e-user-{suffix}"
    other_user_id = f"stage5e-other-{suffix}"
    session_id = f"stage5e-session-{suffix}"
    other_event_id = f"stage5e-other-event-{suffix}"
    event_id = f"stage5e-event-{suffix}"
    try:
        await episodic.add(
            EpisodicEvent(
                event_id=event_id,
                user_id=user_id,
                session_id=session_id,
                event_type="listing_decision",
                payload={"decision": "不考虑顶楼，担心噪音"},
                action="rejected",
            )
        )
        await episodic.add(
            EpisodicEvent(
                event_id=other_event_id,
                user_id=other_user_id,
                session_id=session_id,
                event_type="listing_decision",
                payload={"decision": "不考虑顶楼"},
                action="rejected",
            )
        )
        results = await episodic.query(
            MemoryQueryPlan(
                user_id=user_id,
                session_id=session_id,
                episodic_scope=EpisodicScope.USER,
                max_episodic_items=5,
            ),
            MemoryQuery(
                user_id=user_id,
                session_id=session_id,
                query_text="顶楼噪音",
            ),
        )
        assert [item.event_id for item in results] == [event_id]
        print("stage 5E semantic memory integration: PASS")
        print(f"provider={provider.provider_name}/{provider.model_name} dimension={provider.dimension}")
        print(f"collection={config.chroma_episodic_collection}")
    finally:
        profile.collection.delete(ids=[profile.key(user_id)])
        episodic.collection.delete(ids=[event_id, other_event_id])
        await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(smoke())
