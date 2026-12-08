"""Read-only orchestration for the four Memory layers."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from .config import MemoryConfig
from .contracts import MemoryQueryPolicy
from .models import MemoryQuery, MemoryReadResult, MemoryStatus
from .repository import MemoryStores


class DefaultMemoryReader:
    """Read the layers independently and degrade failures per layer."""

    def __init__(
        self,
        stores: MemoryStores,
        *,
        policy: MemoryQueryPolicy,
        config: MemoryConfig | None = None,
    ) -> None:
        self.stores = stores
        self.policy = policy
        self.config = config or MemoryConfig()

    async def read(self, query: MemoryQuery) -> MemoryReadResult:
        plan = self.policy.plan(query)
        statuses: dict[str, MemoryStatus] = {}
        errors: dict[str, str] = {}
        working = ()
        summary = None
        profile = None
        episodic = ()

        if plan.include_working:
            working, status, error = await self._call(
                "working",
                lambda: self.stores.working.read_recent(
                    user_id=plan.user_id,
                    session_id=plan.session_id,
                    limit=plan.max_working_items,
                ),
            )
            statuses["working"] = status
            if error:
                errors["working"] = error
        else:
            statuses["working"] = MemoryStatus.SKIPPED

        if plan.include_summary:
            summary, status, error = await self._call(
                "summary",
                lambda: self.stores.summary.get(
                    user_id=plan.user_id,
                    session_id=plan.session_id,
                ),
            )
            statuses["summary"] = status
            if error:
                errors["summary"] = error
        else:
            statuses["summary"] = MemoryStatus.SKIPPED

        if plan.include_profile:
            profile, status, error = await self._call(
                "profile",
                lambda: self.stores.profile.get(user_id=plan.user_id),
            )
            statuses["profile"] = status
            if error:
                errors["profile"] = error
        else:
            statuses["profile"] = MemoryStatus.SKIPPED

        if plan.episodic_scope.value == "none":
            statuses["episodic"] = MemoryStatus.SKIPPED
        else:
            episodic, status, error = await self._call(
                "episodic",
                lambda: self.stores.episodic.query(plan, query),
            )
            statuses["episodic"] = status
            if error:
                errors["episodic"] = error

        overall = self._overall_status(statuses)
        return MemoryReadResult(
            plan=plan,
            working=working or (),
            summary=summary,
            profile=profile,
            episodic=episodic or (),
            layer_status=statuses,
            overall_status=overall,
            errors=errors,
        )

    async def _call(
        self,
        layer: str,
        operation: Callable[[], Awaitable[Any]],
    ) -> tuple[Any, MemoryStatus, str | None]:
        del layer
        try:
            value = await asyncio.wait_for(
                operation(),
                timeout=self.config.read_timeout_seconds,
            )
            return value, MemoryStatus.OK, None
        except asyncio.TimeoutError:
            return None, MemoryStatus.UNAVAILABLE, "timeout"
        except Exception as exc:  # noqa: BLE001 - backend boundary
            return None, MemoryStatus.UNAVAILABLE, type(exc).__name__

    @staticmethod
    def _overall_status(statuses: dict[str, MemoryStatus]) -> MemoryStatus:
        active = [status for status in statuses.values() if status is not MemoryStatus.SKIPPED]
        if not active:
            return MemoryStatus.SKIPPED
        if all(status is MemoryStatus.UNAVAILABLE for status in active):
            return MemoryStatus.UNAVAILABLE
        if any(status in {MemoryStatus.UNAVAILABLE, MemoryStatus.PARTIAL, MemoryStatus.INVALID} for status in active):
            return MemoryStatus.PARTIAL
        return MemoryStatus.OK
