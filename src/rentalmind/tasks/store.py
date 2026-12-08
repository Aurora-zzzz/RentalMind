"""In-memory and Redis projections for long-lived Agentic Tasks."""

from __future__ import annotations

import json
from typing import Any

from .models import TaskState


class InMemoryTaskStore:
    def __init__(self) -> None:
        self._states: dict[str, TaskState] = {}

    def create(self, state: TaskState) -> None:
        if state.task_id in self._states:
            raise ValueError(f"task already exists: {state.task_id}")
        self._states[state.task_id] = state

    def load(self, task_id: str) -> TaskState | None:
        return self._states.get(task_id)

    def save(self, state: TaskState) -> None:
        current = self._states.get(state.task_id)
        if current is not None and state.version < current.version:
            raise ValueError("task version cannot move backwards")
        self._states[state.task_id] = state


class RedisTaskStore:
    def __init__(self, client: Any, *, namespace: str = "rentalmind:runtime") -> None:
        self.client = client
        self.namespace = namespace.rstrip(":")

    def _key(self, task_id: str) -> str:
        return f"{self.namespace}:task:{task_id}"

    def create(self, state: TaskState) -> None:
        encoded = json.dumps(state.to_dict(), ensure_ascii=False, separators=(",", ":"))
        if not self.client.set(self._key(state.task_id), encoded, nx=True):
            raise ValueError(f"task already exists: {state.task_id}")

    def load(self, task_id: str) -> TaskState | None:
        value = self.client.get(self._key(task_id))
        if value is None:
            return None
        if isinstance(value, bytes):
            value = value.decode("utf-8")
        return TaskState.from_dict(json.loads(value))

    def save(self, state: TaskState) -> None:
        current = self.load(state.task_id)
        if current is not None and state.version < current.version:
            raise ValueError("task version cannot move backwards")
        self.client.set(
            self._key(state.task_id),
            json.dumps(state.to_dict(), ensure_ascii=False, separators=(",", ":")),
        )


__all__ = ["InMemoryTaskStore", "RedisTaskStore"]
