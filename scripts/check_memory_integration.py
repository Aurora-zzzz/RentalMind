"""Smoke-test the stage 5D Memory path against existing RentalMind containers.

The script is intentionally opt-in and cleans up the unique records it creates.
It does not start, stop, migrate or delete any Docker container or volume.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from rentalmind.configuration import read_dotenv  # noqa: E402
from rentalmind.llm.fake import ScriptedFakeLLM  # noqa: E402
from rentalmind.memory.backends.chroma_stores import (  # noqa: E402
    ChromaEpisodicStore,
    ChromaProfileStore,
)
from rentalmind.memory.backends.redis_stores import (  # noqa: E402
    RedisSummaryMemoryStore,
    RedisWorkingMemoryStore,
)
from rentalmind.memory.config import MemoryConfig  # noqa: E402
from rentalmind.memory.models import ProfileItem
from rentalmind.memory.models import (  # noqa: E402
    EpisodicEvent,
    EpisodicScope,
    MemoryQuery,
    MemoryQueryPlan,
    ProfileDocument,
    SessionSummary,
    WorkingTurn,
)
from rentalmind.memory.reader import DefaultMemoryReader  # noqa: E402
from rentalmind.memory.repository import MemoryStores  # noqa: E402
from rentalmind.memory.writer import DefaultMemoryWriter  # noqa: E402
from rentalmind.runtime.messages import Message  # noqa: E402
from rentalmind.runtime.loop import Runtime  # noqa: E402
from rentalmind.capabilities.registry import CapabilityRegistry  # noqa: E402


def _host_redis_url(raw_url: str) -> str:
    parsed = urlsplit(raw_url)
    if parsed.hostname not in {"redis", "rentalmind-redis"}:
        return raw_url
    userinfo = ""
    if parsed.username is not None:
        userinfo = parsed.username
        if parsed.password is not None:
            userinfo += ":" + parsed.password
        userinfo += "@"
    return urlunsplit(
        (
            parsed.scheme,
            userinfo + "127.0.0.1:16379",
            "/1",
            parsed.query,
            parsed.fragment,
        )
    )


def memory_connection_settings() -> dict[str, str]:
    container_mode = os.getenv("RENTALMIND_CONTAINER_MODE") == "1"
    values = read_dotenv(PROJECT_ROOT / ".env")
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
    return values


def build_config() -> MemoryConfig:
    values = memory_connection_settings()
    values["MEMORY_NAMESPACE"] = os.getenv("RENTALMIND_INTEGRATION_NAMESPACE", "rentalmindpy_it")
    # The legacy .env may contain the old ``bge`` label.  5D's persistence
    # smoke is intentionally model-free; 5E provides explicit provider tests.
    values["EMBEDDING_PROVIDER"] = "hash"
    values["EMBEDDING_MODEL"] = "hash-v1"
    values["EMBEDDING_DIMENSION"] = "64"
    values["MEMORY_WORKING_MAX_ITEMS"] = "20"
    values["MEMORY_WORKING_COMPACTION_THRESHOLD"] = "20"
    return MemoryConfig.from_env(values)


async def smoke() -> None:
    config = build_config()
    try:
        import redis.asyncio as redis  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "stage 5D smoke test requires the 'redis' dependency; install with pip install -e .[memory]"
        ) from exc

    redis_client = redis.from_url(config.redis_url, decode_responses=True)
    working = RedisWorkingMemoryStore(config=config, client=redis_client)
    summary = RedisSummaryMemoryStore(config=config, client=redis_client)
    # Remote Chroma uses the small HTTP adapter in the memory backend.  This
    # avoids requiring local ONNX/HNSW binaries on the Python host while still
    # exercising the real rentalmind-chromadb service.
    profile = ChromaProfileStore(config=config)
    episodic = ChromaEpisodicStore(config=config)
    stores = MemoryStores(
        working=working,
        summary=summary,
        profile=profile,
        episodic=episodic,
    )

    suffix = uuid4().hex[:12]
    user_id = f"stage5d-user-{suffix}"
    session_id = f"stage5d-session-{suffix}"
    event_id = f"stage5d-event-{suffix}"
    working_key = working.key(user_id, session_id)
    summary_key = summary.key(user_id, session_id)
    try:
        await working.append(
            user_id=user_id,
            session_id=session_id,
            turn=WorkingTurn(role="user", content="stage 5D working smoke"),
        )
        assert (await working.read_recent(user_id=user_id, session_id=session_id, limit=2))[0].content == "stage 5D working smoke"

        await summary.upsert(
            user_id=user_id,
            summary=SessionSummary(session_id=session_id, summary="stage 5D summary"),
        )
        assert (await summary.get(user_id=user_id, session_id=session_id)).summary == "stage 5D summary"

        await profile.upsert(ProfileDocument(user_id=user_id, items=(ProfileItem("pref", "commute_target", "stage-5d", "preference"),)))
        stored_profile = await profile.get(user_id=user_id)
        assert stored_profile is not None
        assert tuple(item.value for item in stored_profile.items) == ("stage-5d",)

        await episodic.add(
            EpisodicEvent(
                event_id=event_id,
                user_id=user_id,
                session_id=session_id,
                event_type="stage5d_smoke",
                payload={"ok": True},
            )
        )
        events = await episodic.query(
            MemoryQueryPlan(
                user_id=user_id,
                session_id=session_id,
                episodic_scope=EpisodicScope.USER,
            ),
            MemoryQuery(user_id=user_id, session_id=session_id),
        )
        assert [item.event_id for item in events] == [event_id]

        reader = DefaultMemoryReader(stores, config=config)
        writer = DefaultMemoryWriter(stores, config=config, llm=ScriptedFakeLLM(responses=[
            Message.assistant('{"profile_candidates":[{"key":"floor_preference","value":"avoid top floor",'
                              '"operation":"upsert","category":"preference","confidence":1}]}')
        ]))
        runtime = Runtime(
            llm=ScriptedFakeLLM(responses=[Message.assistant("stage 5D runtime ok")]),
            registry=CapabilityRegistry(),
            memory_reader=reader,
            memory_writer=writer,
        )
        result = await runtime.run(
            user_id=user_id,
            session_id=session_id,
            user_message="以后不考虑顶楼",
        )
        assert result.final_message == "stage 5D runtime ok"
        persisted_profile = await profile.get(user_id=user_id)
        assert persisted_profile is not None
        assert any(item.value == "avoid top floor" for item in persisted_profile.items)
        print("stage 5D memory integration: PASS")
        redis_address = urlsplit(config.redis_url)
        print(
            f"redis_host={redis_address.hostname}:{redis_address.port or 6379} "
            f"chroma_host={config.chroma_host}:{config.chroma_port}"
        )
        print(f"namespace={config.memory_namespace}")
    finally:
        await redis_client.delete(working_key, summary_key)
        profile.collection.delete(ids=[profile.key(user_id)])
        episodic.collection.delete(ids=[event_id])
        await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(smoke())

