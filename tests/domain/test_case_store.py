import asyncio

import pytest

from rentalmind.domain.rental.case import RentalCase
from rentalmind.domain.rental.case_store import InMemoryRentalCaseStore, RedisRentalCaseStore


class RedisNamespace:
    def __init__(self):
        self.rows = {}
        self.active = {}

    async def hvals(self, key):
        return list(self.rows.get(key, {}).values())

    async def hget(self, key, field):
        return self.rows.get(key, {}).get(field)

    async def hset(self, key, field, value):
        self.rows.setdefault(key, {})[field] = value

    async def get(self, key):
        return self.active.get(key)

    async def set(self, key, value):
        self.active[key] = value


@pytest.mark.parametrize("store", [InMemoryRentalCaseStore(), RedisRentalCaseStore(RedisNamespace(), "test")])
def test_case_store_scope_multi_case_update_and_archive(store):
    async def run():
        first, second = RentalCase("u", "First"), RentalCase("u", "Second")
        await store.save(first)
        await store.save(second)
        await store.activate("u", "s1", first.case_id)
        await store.activate("u", "s2", second.case_id)
        assert (await store.active("u", "s1")).case_id == first.case_id
        assert (await store.active("u", "s2")).case_id == second.case_id
        assert await store.active("other", "s1") is None
        with pytest.raises(ValueError):
            await store.activate("other", "s1", first.case_id)
        first.constraints = {"max_rent": 3000}
        await store.save(first)
        assert (await store.active("u", "s1")).constraints == first.constraints
        first.status = "archived"
        await store.save(first)
        assert await store.active("u", "s1") is None
        assert (await store.active("u", "s2")).status == "active"
    asyncio.run(run())
