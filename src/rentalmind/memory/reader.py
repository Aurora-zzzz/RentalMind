"""Fetch the push snapshot once and isolate failures per store."""

import asyncio
from dataclasses import replace

from .config import MemoryConfig
from .models import MemoryQueryPlan, MemoryReadResult, MemoryRecordStatus, MemoryStatus


class DefaultMemoryReader:
    def __init__(self, stores, *, config=None):
        self.stores = stores
        self.config = config or MemoryConfig()

    async def read(self, query):
        plan = MemoryQueryPlan(query.user_id, query.session_id, include_profile=query.user_id != "anonymous",
                               max_working_items=self.config.working_max_items)
        scope = {"user_id": query.user_id, "session_id": query.session_id}
        statuses, errors, fields = {"episodic": MemoryStatus.SKIPPED}, {}, {}
        async def read(layer, op):
            try:
                fields[layer] = await asyncio.wait_for(op, self.config.read_timeout_seconds)
                statuses[layer] = MemoryStatus.OK
            except Exception as exc:
                statuses[layer] = MemoryStatus.UNAVAILABLE
                errors[layer] = type(exc).__name__
        operations = [read("working", self.stores.working.read_recent(limit=plan.max_working_items, **scope)),
                      read("summary", self.stores.summary.get(**scope))]
        if plan.include_profile:
            operations.append(read("profile", self.stores.profile.get(user_id=query.user_id)))
        else:
            statuses["profile"] = MemoryStatus.SKIPPED
        await asyncio.gather(*operations)
        profile = fields.get("profile")
        if profile:
            fields["profile"] = replace(profile, items=tuple(i for i in profile.items if i.status == MemoryRecordStatus.ACTIVE))
        overall = MemoryStatus.OK if not errors else MemoryStatus.PARTIAL if fields else MemoryStatus.UNAVAILABLE
        return MemoryReadResult(plan, **fields, layer_status=statuses, errors=errors, overall_status=overall)
