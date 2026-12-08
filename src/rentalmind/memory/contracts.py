"""Interfaces for memory stores and bounded memory services.

Implementations in later stages may use Redis, Chroma or test doubles.  None
of these protocols grants permission to modify RunState or the canonical Event
Log; Runtime remains the owner of those objects.
"""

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
    async def append(self, *, user_id: str, session_id: str, turn: WorkingTurn) -> None:
        """Append one turn and apply the backend's retention policy."""

    async def read_recent(self, *, user_id: str, session_id: str, limit: int) -> tuple[WorkingTurn, ...]:
        """Read recent turns without changing canonical Runtime state."""

    async def trim(self, *, user_id: str, session_id: str, keep: int) -> None:
        """Trim only after a successful summary/compaction decision."""

    async def delete(self, *, user_id: str, session_id: str) -> None:
        """Delete all working turns for one exact user/session scope."""

    async def delete_user(self, *, user_id: str) -> None:
        """Delete all working sessions for one exact user scope."""


class SummaryMemoryStore(Protocol):
    async def get(self, *, user_id: str, session_id: str) -> SessionSummary | None:
        """Return the current session summary, if one exists."""

    async def upsert(self, *, user_id: str, summary: SessionSummary) -> None:
        """Persist a newer version without deleting a valid old version first."""

    async def delete(self, *, user_id: str, session_id: str) -> None:
        """Delete one exact session summary."""

    async def delete_user(self, *, user_id: str) -> None:
        """Delete all session summaries for one exact user scope."""


class ProfileMemoryStore(Protocol):
    async def get(self, *, user_id: str) -> ProfileDocument | None:
        """Read one user's profile by exact user identity."""

    async def upsert(self, profile: ProfileDocument) -> None:
        """Persist a validated profile document."""

    async def delete(self, *, user_id: str) -> None:
        """Delete one exact user's profile document."""


class EpisodicMemoryStore(Protocol):
    async def add(self, event: EpisodicEvent) -> None:
        """Persist an idempotent historical event."""

    async def query(self, plan: MemoryQueryPlan, query: MemoryQuery) -> tuple[EpisodicEvent, ...]:
        """Search only within the scope and filters authorized by the plan."""

    async def delete_user(self, *, user_id: str) -> None:
        """Delete all episodic records for one exact user boundary."""


class MemoryRepository(Protocol):
    """The four logical stores grouped behind one dependency boundary."""

    working: WorkingMemoryStore
    summary: SummaryMemoryStore
    profile: ProfileMemoryStore
    episodic: EpisodicMemoryStore


class MemoryQueryPolicy(Protocol):
    def plan(self, query: MemoryQuery) -> MemoryQueryPlan:
        """Return an explicit, auditable read plan without performing I/O."""


class MemoryReader(Protocol):
    async def read(self, query: MemoryQuery) -> MemoryReadResult:
        """Read memory layers according to a policy and degrade per layer."""


class MemoryCandidateExtractor(Protocol):
    async def extract(self, request: MemoryWriteRequest) -> Sequence[MemoryCandidate]:
        """Return candidates; do not persist them or modify Runtime state."""


class SummaryCompactor(Protocol):
    async def compact(
        self,
        *,
        session_id: str,
        previous: SessionSummary | None,
        turns: Sequence[WorkingTurn],
        covered_event_seq: int,
    ) -> SessionSummary:
        """Produce one bounded summary; never delete Working Memory itself."""


class MemoryConsolidator(Protocol):
    def consolidate(
        self,
        *,
        existing_profile: ProfileDocument | None,
        existing_events: Sequence[EpisodicEvent],
        candidates: Sequence[MemoryCandidate],
    ) -> Sequence[MemoryCandidate]:
        """Deduplicate and resolve conflicts before persistence."""


class MemoryWriter(Protocol):
    async def write(self, request: MemoryWriteRequest) -> MemoryWriteResult:
        """Persist post-run memory without owning the Runtime loop."""
