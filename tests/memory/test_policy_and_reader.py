from __future__ import annotations

import asyncio

from rentalmind.memory.models import (
    EpisodicEvent,
    EpisodicScope,
    MemoryQuery,
    MemoryStatus,
    ProfileDocument,
    SessionSummary,
    WorkingTurn,
)
from rentalmind.memory.policy import DefaultMemoryQueryPolicy
from rentalmind.memory.reader import DefaultMemoryReader
from rentalmind.memory.repository import MemoryStores


def test_policy_keeps_ordinary_requests_out_of_cross_session_episodic_memory() -> None:
    policy = DefaultMemoryQueryPolicy()

    ordinary = policy.plan(
        MemoryQuery(
            user_id="user-1",
            session_id="session-1",
            query_text="帮我找预算 5000 的两居室",
        )
    )
    historical = policy.plan(
        MemoryQuery(
            user_id="user-1",
            session_id="session-1",
            query_text="上次为什么没选这套房",
        )
    )
    session = policy.plan(
        MemoryQuery(
            user_id="user-1",
            session_id="session-1",
            query_text="前面提到的预算是多少",
        )
    )

    assert ordinary.episodic_scope is EpisodicScope.NONE
    assert historical.episodic_scope is EpisodicScope.USER
    assert session.episodic_scope is EpisodicScope.SESSION


def test_anonymous_compatibility_identity_cannot_read_profile() -> None:
    plan = DefaultMemoryQueryPolicy().plan(
        MemoryQuery(
            user_id="anonymous",
            session_id="session-1",
            query_text="普通找房",
        )
    )
    assert plan.include_profile is False


class _WorkingStore:
    async def read_recent(self, *, user_id: str, session_id: str, limit: int):
        return (WorkingTurn(role="user", content=f"{user_id}:{session_id}"),)


class _SummaryStore:
    async def get(self, *, user_id: str, session_id: str):
        return SessionSummary(session_id=session_id, summary=f"summary:{user_id}")


class _ProfileStore:
    async def get(self, *, user_id: str):
        return ProfileDocument(user_id=user_id, preferences=("地铁附近",))


class _EpisodicStore:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    async def query(self, plan, query):
        if self.fail:
            raise RuntimeError("chroma unavailable")
        return (
            EpisodicEvent(
                event_id="event-1",
                user_id=plan.user_id,
                session_id=query.session_id,
                event_type="listing_decision",
                payload={"action": "rejected"},
            ),
        )


def _reader(*, episodic_fail: bool = False) -> DefaultMemoryReader:
    return DefaultMemoryReader(
        MemoryStores(
            working=_WorkingStore(),
            summary=_SummaryStore(),
            profile=_ProfileStore(),
            episodic=_EpisodicStore(fail=episodic_fail),
        ),
        policy=DefaultMemoryQueryPolicy(),
    )


def test_reader_returns_all_requested_layers_and_skips_episodic_by_default() -> None:
    result = asyncio.run(
        _reader().read(
            MemoryQuery(
                user_id="user-1",
                session_id="session-1",
                query_text="普通找房",
            )
        )
    )

    assert result.overall_status is MemoryStatus.OK
    assert len(result.working) == 1
    assert result.summary is not None
    assert result.profile is not None
    assert result.episodic == ()
    assert result.layer_status["episodic"] is MemoryStatus.SKIPPED


def test_reader_degrades_only_the_failed_episodic_layer() -> None:
    result = asyncio.run(
        _reader(episodic_fail=True).read(
            MemoryQuery(
                user_id="user-1",
                session_id="session-1",
                query_text="上次为什么没选这套房",
            )
        )
    )

    assert result.overall_status is MemoryStatus.PARTIAL
    assert result.layer_status["episodic"] is MemoryStatus.UNAVAILABLE
    assert result.summary is not None
    assert result.profile is not None
    assert result.errors["episodic"] == "RuntimeError"
