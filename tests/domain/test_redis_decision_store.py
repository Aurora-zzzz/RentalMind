from __future__ import annotations

import asyncio

from rentalmind.domain.rental.redis_decision import RedisListingDecisionStore


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.expirations: dict[str, int] = {}

    async def get(self, key: str):
        return self.values.get(key)

    async def set(self, key: str, value: str, *, ex: int):
        self.values[key] = value
        self.expirations[key] = ex
        return True


def test_redis_decision_store_round_trips_current_case_and_ttl() -> None:
    async def run():
        redis = FakeRedis()
        store = RedisListingDecisionStore(redis, namespace="test", ttl_seconds=60)
        await store.save_candidates(
            "user-1",
            "session-a",
            [{"alias": "A", "listing_id": "listing-1"}],
        )
        state = await store.save_decision(
            "user-1", "session-a", "A", "exclude", "太远"
        )
        restored = await store.get_context("user-1", "session-a")
        return redis, state, restored

    redis, state, restored = asyncio.run(run())
    assert state.excluded == ({"listing_id": "listing-1", "reason": "太远"},)
    assert restored.excluded == state.excluded
    assert list(redis.expirations.values()) == [60]
