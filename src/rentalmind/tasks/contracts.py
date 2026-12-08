"""Persistence contract for long-lived Agentic Tasks."""

from __future__ import annotations

from typing import Protocol

from .models import TaskState


class TaskStore(Protocol):
    def create(self, state: TaskState) -> None:
        """Create a task and reject accidental ID reuse."""

    def load(self, task_id: str) -> TaskState | None:
        """Load the latest task projection."""

    def save(self, state: TaskState) -> None:
        """Persist a newer task projection."""


__all__ = ["TaskStore"]
