"""Concrete dependency container for the four logical memory stores."""

from __future__ import annotations

from dataclasses import dataclass

from .contracts import (
    EpisodicMemoryStore,
    ProfileMemoryStore,
    SummaryMemoryStore,
    WorkingMemoryStore,
)


@dataclass(frozen=True, slots=True)
class MemoryStores:
    """Groups store implementations without adding orchestration behavior."""

    working: WorkingMemoryStore
    summary: SummaryMemoryStore
    profile: ProfileMemoryStore
    episodic: EpisodicMemoryStore
