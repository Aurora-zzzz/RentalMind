from __future__ import annotations

import asyncio
import json

from rentalmind.memory.backends.chroma_stores import ChromaEpisodicStore, ChromaProfileStore
from rentalmind.memory.backends.redis_stores import (
    RedisSummaryMemoryStore,
    RedisWorkingMemoryStore,
)
from rentalmind.memory.config import MemoryConfig
from rentalmind.memory.models import (
    EpisodicEvent,
    EpisodicScope,
    MemoryQuery,
    MemoryQueryPlan,
    ProfileDocument,
    SessionSummary,
    WorkingTurn,
)


class _FakeRedis:
    def __init__(self) -> None:
        self.lists: dict[str, list[str]] = {}
        self.values: dict[str, str] = {}
        self.sets: dict[str, set[str]] = {}
        self.expiries: dict[str, int] = {}

    async def sadd(self, key: str, value: str) -> None:
        self.sets.setdefault(key, set()).add(value)

    async def smembers(self, key: str):
        return set(self.sets.get(key, set()))

    async def srem(self, key: str, value: str) -> None:
        self.sets.get(key, set()).discard(value)

    async def rpush(self, key: str, value: str) -> None:
        self.lists.setdefault(key, []).append(value)

    async def expire(self, key: str, seconds: int) -> None:
        self.expiries[key] = seconds

    async def ltrim(self, key: str, start: int, end: int) -> None:
        values = self.lists.get(key, [])
        self.lists[key] = values[start : end + 1 if end != -1 else None]

    async def lrange(self, key: str, start: int, end: int):
        values = self.lists.get(key, [])
        return values[start : end + 1 if end != -1 else None]

    async def delete(self, key: str) -> None:
        self.lists.pop(key, None)
        self.values.pop(key, None)
        self.sets.pop(key, None)

    async def get(self, key: str):
        return self.values.get(key)

    async def set(self, key: str, value: str, *, ex: int) -> None:
        self.values[key] = value
        self.expiries[key] = ex


class _FakeCollection:
    def __init__(self) -> None:
        self.documents: dict[str, str] = {}
        self.metadatas: dict[str, dict[str, object]] = {}
        self.embeddings: dict[str, list[float]] = {}

    def upsert(self, *, ids, documents, metadatas, embeddings) -> None:
        for item_id, document, metadata, embedding in zip(ids, documents, metadatas, embeddings):
            self.documents[item_id] = document
            self.metadatas[item_id] = metadata
            self.embeddings[item_id] = embedding

    def get(self, *, ids=None, where=None, limit=None):
        selected = list(self.documents)
        if ids is not None:
            selected = [item_id for item_id in ids if item_id in self.documents]
        elif where:
            clauses = where.get("$and") if "$and" in where else [where]
            selected = [
                item_id
                for item_id in selected
                if all(
                    all(self.metadatas[item_id].get(key) == value for key, value in clause.items())
                    for clause in clauses
                )
            ]
        if limit is not None:
            selected = selected[:limit]
        return {
            "ids": selected,
            "documents": [self.documents[item_id] for item_id in selected],
            "metadatas": [self.metadatas[item_id] for item_id in selected],
        }

    def delete(self, *, ids):
        for item_id in ids:
            self.documents.pop(item_id, None)
            self.metadatas.pop(item_id, None)
            self.embeddings.pop(item_id, None)

    def query(self, *, query_embeddings, n_results, where):
        result = self.get(where=where, limit=n_results)
        return {
            "documents": [result["documents"]],
            "distances": [[0.0 for _ in result["documents"]]],
        }


def test_redis_stores_round_trip_working_and_summary_with_retention() -> None:
    async def scenario() -> None:
        config = MemoryConfig(working_max_items=2)
        redis = _FakeRedis()
        working = RedisWorkingMemoryStore(config=config, client=redis)
        summary = RedisSummaryMemoryStore(config=config, client=redis)

        for index in range(3):
            await working.append(
                user_id="user-1",
                session_id="session-1",
                turn=WorkingTurn(role="user", content=str(index)),
            )
        await summary.upsert(
            user_id="user-1",
            summary=SessionSummary(session_id="session-1", summary="compressed"),
        )
        await summary.upsert(
            user_id="user-1",
            summary=SessionSummary(
                session_id="session-1",
                summary="older must not replace newer",
                version=1,
            ),
        )

        turns = await working.read_recent(user_id="user-1", session_id="session-1", limit=10)
        stored_summary = await summary.get(user_id="user-1", session_id="session-1")
        assert [turn.content for turn in turns] == ["1", "2"]
        assert stored_summary is not None
        assert stored_summary.summary == "compressed"
        assert redis.expiries[working.key("user-1", "session-1")] == config.working_ttl_seconds

    asyncio.run(scenario())


def test_redis_memory_keys_are_collision_safe_for_user_and_session_ids() -> None:
    config = MemoryConfig(memory_namespace="rentalmind-test")
    working = RedisWorkingMemoryStore(config=config, client=_FakeRedis())
    summary = RedisSummaryMemoryStore(config=config, client=_FakeRedis())

    assert working.key("u:a", "b") != working.key("u", "a:b")
    assert summary.key("u:a", "b") != summary.key("u", "a:b")
    assert working.key("u\x00", "b") != working.key("u", "\x00b")
    assert summary.key("u\x00", "b") != summary.key("u", "\x00b")
    assert ":v2:" in working.key("user", "session")


def test_redis_working_append_is_idempotent_by_source_event_id() -> None:
    async def scenario() -> None:
        redis = _FakeRedis()
        working = RedisWorkingMemoryStore(client=redis)
        turn = WorkingTurn(
            role="user",
            content="补充信息",
            source_event_id="event-1",
        )
        await working.append(user_id="user-1", session_id="session-1", turn=turn)
        await working.append(user_id="user-1", session_id="session-1", turn=turn)
        turns = await working.read_recent(user_id="user-1", session_id="session-1", limit=10)
        assert len(turns) == 1

    asyncio.run(scenario())


def test_chroma_stores_use_exact_profile_lookup_and_filtered_episodic_query() -> None:
    async def scenario() -> None:
        profile_collection = _FakeCollection()
        episodic_collection = _FakeCollection()
        profile_store = ChromaProfileStore(collection=profile_collection)
        episodic_store = ChromaEpisodicStore(collection=episodic_collection)

        await profile_store.upsert(ProfileDocument(user_id="user-1", preferences=("地铁附近",)))
        profile = await profile_store.get(user_id="user-1")
        assert profile is not None
        assert profile.preferences == ("地铁附近",)

        await episodic_store.add(
            EpisodicEvent(
                event_id="event-1",
                user_id="user-1",
                session_id="session-1",
                event_type="listing_decision",
                payload={"action": "rejected"},
                listing_id="listing-1",
            )
        )
        results = await episodic_store.query(
            MemoryQueryPlan(
                user_id="user-1",
                session_id="session-1",
                episodic_scope=EpisodicScope.USER,
                filters={"listing_id": "listing-1", "user_id": "attacker-user"},
            ),
            MemoryQuery(
                user_id="user-1",
                session_id="session-1",
                query_text="为什么没选",
            ),
        )
        assert [item.event_id for item in results] == ["event-1"]

    asyncio.run(scenario())


def test_chroma_stores_delete_exact_profile_and_user_episodic_records() -> None:
    async def scenario() -> None:
        profile_collection = _FakeCollection()
        episodic_collection = _FakeCollection()
        profile_store = ChromaProfileStore(collection=profile_collection)
        episodic_store = ChromaEpisodicStore(collection=episodic_collection)
        await profile_store.upsert(ProfileDocument(user_id="delete-user", preferences=("地铁附近",)))
        await episodic_store.add(
            EpisodicEvent(
                event_id="delete-event",
                user_id="delete-user",
                session_id="session-1",
                event_type="decision",
                payload={"reason": "cleanup"},
            )
        )
        await episodic_store.add(
            EpisodicEvent(
                event_id="keep-event",
                user_id="keep-user",
                session_id="session-1",
                event_type="decision",
                payload={"reason": "keep"},
            )
        )

        await profile_store.delete(user_id="delete-user")
        await episodic_store.delete_user(user_id="delete-user")
        assert await profile_store.get(user_id="delete-user") is None
        assert "delete-event" not in episodic_collection.documents
        assert "keep-event" in episodic_collection.documents

    asyncio.run(scenario())
