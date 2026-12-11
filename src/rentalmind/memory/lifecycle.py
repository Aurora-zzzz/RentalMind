"""Explicit lifecycle operations for the four Memory layers.

Deletion is intentionally separate from normal post-run writing.  A caller
must provide the exact user scope and may optionally provide one session; the
service never accepts a broad or unscoped wildcard.  Runtime remains the owner
of RunState and EventLog; this service only coordinates registered Memory
stores.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from .repository import MemoryStores


@dataclass(frozen=True, slots=True)
class MemoryDeletionResult:
    user_id: str
    session_id: str | None
    deleted_layers: tuple[str, ...]
    errors: dict[str, str]

    @property
    def completed(self) -> bool:
        expected_layers = 4 if self.session_id is None else 2
        return not self.errors and len(self.deleted_layers) == expected_layers


class MemoryLifecycleService:
    """Coordinate exact-scope deletion without creating another Agent loop."""

    def __init__(self, stores: MemoryStores) -> None:
        self.stores = stores

    async def delete_user(self, *, user_id: str) -> MemoryDeletionResult:
        user = str(user_id or "").strip()
        if not user or user == "anonymous":
            raise ValueError("delete_user requires a non-anonymous user_id")
        operations = {
            "working": lambda: self.stores.working.delete_user(user_id=user),
            "summary": lambda: self.stores.summary.delete_user(user_id=user),
            "profile": lambda: self.stores.profile.delete(user_id=user),
            "episodic": lambda: self.stores.episodic.delete_user(user_id=user),
        }
        return await self._run_operations(user, None, operations)

    async def delete_session(self, *, user_id: str, session_id: str) -> MemoryDeletionResult:
        user = str(user_id or "").strip()
        session = str(session_id or "").strip()
        if not user or user == "anonymous":
            raise ValueError("delete_session requires a non-anonymous user_id")
        if not session:
            raise ValueError("delete_session requires a session_id")
        operations = {
            "working": lambda: self.stores.working.delete(user_id=user, session_id=session),
            "summary": lambda: self.stores.summary.delete(user_id=user, session_id=session),
        }
        return await self._run_operations(user, session, operations)

    @staticmethod
    async def _run_operations(
        user_id: str,
        session_id: str | None,
        operations,
    ) -> MemoryDeletionResult:
        deleted: list[str] = []
        errors: dict[str, str] = {}
        for layer, operation in operations.items():
            try:
                await asyncio.wait_for(operation(), timeout=10.0)
                deleted.append(layer)
            except Exception as exc:  # noqa: BLE001 - report per-layer outcome
                errors[layer] = f"{type(exc).__name__}: {exc}"
        return MemoryDeletionResult(
            user_id=user_id,
            session_id=session_id,
            deleted_layers=tuple(deleted),
            errors=errors,
        )


__all__ = ["MemoryDeletionResult", "MemoryLifecycleService"]
