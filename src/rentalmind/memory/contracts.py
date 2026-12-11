"""Contracts shared by local and remote memory stores."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from .models import (
    EpisodicEvent,
    MemoryCandidate,
    MemoryQuery,
    MemoryQueryPlan,
    MemoryReadResult,
    MemoryWriteRequest,
    MemoryWriteResult,
    ProfileDocument,
    SessionSummary,
    WorkingTurn,
)


class WorkingMemoryStore(Protocol):
    async def append(self, *, user_id: str, session_id: str, turn: WorkingTurn) -> None: ...

    async def read_recent(self, *, user_id: str, session_id: str, limit: int) -> tuple[WorkingTurn, ...]: ...

    async def trim(self, *, user_id: str, session_id: str, covered_ids: tuple[str, ...]) -> None: ...

    async def delete(self, *, user_id: str, session_id: str) -> None: ...

    async def delete_user(self, *, user_id: str) -> None: ...


class SummaryMemoryStore(Protocol):
    async def get(self, *, user_id: str, session_id: str) -> SessionSummary | None: ...

    async def upsert(self, *, user_id: str, summary: SessionSummary) -> bool: ...

    async def delete(self, *, user_id: str, session_id: str) -> None: ...

    async def delete_user(self, *, user_id: str) -> None: ...


class ProfileMemoryStore(Protocol):
    async def get(self, *, user_id: str) -> ProfileDocument | None: ...

    async def upsert(self, profile: ProfileDocument) -> None: ...

    async def delete(self, *, user_id: str) -> None: ...


class EpisodicMemoryStore(Protocol):
    async def add(self, event: EpisodicEvent) -> None: ...

    async def query(self, plan: MemoryQueryPlan, query: MemoryQuery) -> tuple[EpisodicEvent, ...]: ...

    async def delete_user(self, *, user_id: str) -> None: ...


class MemoryRepository(Protocol):
    """The four logical stores grouped behind one dependency boundary."""

    working: WorkingMemoryStore
    summary: SummaryMemoryStore
    profile: ProfileMemoryStore
    episodic: EpisodicMemoryStore


class MemoryReader(Protocol):
    async def read(self, query: MemoryQuery) -> MemoryReadResult: ...


class MemoryCandidateExtractor(Protocol):
    async def extract(self, request: MemoryWriteRequest, *, profile: ProfileDocument | None = None) -> Sequence[MemoryCandidate]: ...


class SummaryCompactor(Protocol):
    async def compact(
        self,
        *,
        session_id: str,
        previous: SessionSummary | None,
        turns: Sequence[WorkingTurn],
        covered_event_seq: int,
    ) -> SessionSummary: ...


class MemoryWriter(Protocol):
    async def write(self, request: MemoryWriteRequest) -> MemoryWriteResult: ...
