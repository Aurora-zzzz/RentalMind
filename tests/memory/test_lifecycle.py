from __future__ import annotations

import asyncio

from rentalmind.memory.backends.in_memory import local_stores
from rentalmind.memory.config import MemoryConfig
from rentalmind.memory.embeddings import HashEmbeddingProvider
from rentalmind.memory.lifecycle import MemoryLifecycleService
from rentalmind.memory.models import ProfileItem
from rentalmind.memory.models import (
    EpisodicEvent,
    MemoryQuery,
    MemoryQueryPlan,
    ProfileDocument,
    SessionSummary,
    WorkingTurn,
)


def test_memory_lifecycle_deletes_exact_session_and_user_scope() -> None:
    async def scenario() -> None:
        stores = local_stores(MemoryConfig(), HashEmbeddingProvider())
        await stores.working.append(
            user_id="user-a",
            session_id="session-a",
            turn=WorkingTurn(role="user", content="租房"),
        )
        await stores.working.append(
            user_id="user-a",
            session_id="session-b",
            turn=WorkingTurn(role="user", content="保留"),
        )
        await stores.summary.upsert(
            user_id="user-a",
            summary=SessionSummary(session_id="session-a", summary="删除"),
        )
        await stores.profile.upsert(ProfileDocument(user_id="user-a", items=(ProfileItem("pref", "commute_target", "地铁附近", "preference"),)))
        await stores.episodic.add(
            EpisodicEvent(
                event_id="memory-a",
                user_id="user-a",
                session_id="session-a",
                event_type="decision",
                payload={"reason": "删除"},
            )
        )

        service = MemoryLifecycleService(stores)
        session_result = await service.delete_session(
            user_id="user-a",
            session_id="session-a",
        )
        assert session_result.completed is True
        assert await stores.working.read_recent(user_id="user-a", session_id="session-a", limit=10) == ()
        assert await stores.summary.get(user_id="user-a", session_id="session-a") is None
        assert await stores.working.read_recent(user_id="user-a", session_id="session-b", limit=10)

        user_result = await service.delete_user(user_id="user-a")
        assert user_result.completed is True
        assert await stores.profile.get(user_id="user-a") is None
        assert await stores.episodic.query(
            plan=MemoryQueryPlan(
                user_id="user-a",
                session_id="session-b",
                episodic_scope="user",
            ),
            query=MemoryQuery(
                user_id="user-a",
                session_id="session-b",
            ),
        ) == ()

    asyncio.run(scenario())


def test_memory_lifecycle_rejects_anonymous_or_unscoped_delete() -> None:
    async def scenario() -> None:
        service = MemoryLifecycleService(local_stores(MemoryConfig(), HashEmbeddingProvider()))
        try:
            await service.delete_user(user_id="anonymous")
        except ValueError as exc:
            assert "non-anonymous" in str(exc)
        else:
            raise AssertionError("anonymous deletion must be rejected")

    asyncio.run(scenario())
