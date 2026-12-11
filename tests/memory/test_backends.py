from __future__ import annotations

import asyncio
import json

from rentalmind.memory.backends.chroma_stores import ChromaEpisodicStore, ChromaProfileStore
from rentalmind.memory.backends.redis_stores import (
    RedisSummaryMemoryStore,
    RedisWorkingMemoryStore,
)
from rentalmind.memory.config import MemoryConfig
from rentalmind.memory.models import ProfileItem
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

    async def eval(self, source, nkeys, key, *args):
        if nkeys == 1:
            self.lists[key] = [row for row in self.lists.get(key, [])
                               if json.loads(row).get("source_event_id") not in args]
            return 1
        index, *values = args
        if "RPUSH" in source:
            event_id, payload, cap, session, ttl = values
            if event_id and any(json.loads(row).get("source_event_id") == event_id
                                for row in self.lists.get(key, [])):
                return 0
            await self.rpush(key, payload)
            await self.ltrim(key, -cap, -1)
        else:
            version, payload, ttl, session = values
            current = await self.get(key)
            if current and json.loads(current)["version"] >= version:
                return 0
            await self.set(key, payload, ex=ttl)
        await self.sadd(index, session)
        await self.expire(key, ttl)
        await self.expire(index, ttl)
        return 1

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

        await profile_store.upsert(ProfileDocument(user_id="user-1", items=(ProfileItem("pref", "commute_target", "地铁附近", "preference"),)))
        profile = await profile_store.get(user_id="user-1")
        assert profile is not None
        assert tuple(item.value for item in profile.items) == ("地铁附近",)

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
        await profile_store.upsert(ProfileDocument(user_id="delete-user", items=(ProfileItem("pref", "commute_target", "地铁附近", "preference"),)))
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


def test_local_and_remote_adapters_share_scope_version_and_delete_contracts():
    from rentalmind.memory.backends.in_memory import local_stores
    from rentalmind.memory.embeddings import HashEmbeddingProvider
    from rentalmind.memory.repository import MemoryStores

    async def run():
        redis = _FakeRedis()
        for stores in (
            local_stores(MemoryConfig(), HashEmbeddingProvider()),
            MemoryStores(RedisWorkingMemoryStore(client=redis), RedisSummaryMemoryStore(client=redis),
                         ChromaProfileStore(collection=_FakeCollection()),
                         ChromaEpisodicStore(collection=_FakeCollection())),
        ):
            scope = {"user_id":"u", "session_id":"s"}
            for event_id in ("old", "old", "late"):
                await stores.working.append(**scope, turn=WorkingTurn("user", event_id, source_event_id=event_id))
            assert len(await stores.working.read_recent(**scope, limit=10)) == 2
            await stores.working.trim(**scope, covered_ids=("old",))
            assert [t.source_event_id for t in await stores.working.read_recent(**scope, limit=10)] == ["late"]
            assert not await stores.working.read_recent(user_id="u", session_id="other", limit=10)
            assert await stores.summary.upsert(user_id="u", summary=SessionSummary("s", "new", version=2))
            assert not await stores.summary.upsert(user_id="u", summary=SessionSummary("s", "old"))
            assert (await stores.summary.get(**scope)).summary == "new"
            await stores.profile.upsert(ProfileDocument("u", version=2))
            await stores.profile.upsert(ProfileDocument("u"))
            assert (await stores.profile.get(user_id="u")).version == 2
            await stores.episodic.add(EpisodicEvent("hidden", "anonymous", "other", "decision", {"reason":"another"}))
            await stores.episodic.add(EpisodicEvent("same", "anonymous", "s", "decision", {"reason":"same"}))
            plan = MemoryQueryPlan("anonymous", "s", episodic_scope=EpisodicScope.USER)
            rows = await stores.episodic.query(plan, MemoryQuery("anonymous", "s", "same"))
            assert [row.event_id for row in rows] == ["same"]
            await stores.working.delete(**scope)
            await stores.summary.delete(**scope)
            await stores.profile.delete(user_id="u")
            await stores.episodic.delete_user(user_id="anonymous")
            assert not await stores.working.read_recent(**scope, limit=10)
            assert await stores.summary.get(**scope) is None
            assert await stores.profile.get(user_id="u") is None
            assert not await stores.episodic.query(plan, MemoryQuery("anonymous", "s", "same"))
    asyncio.run(run())
