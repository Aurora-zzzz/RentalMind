"""Registry for executable, bounded Agentic Task specifications."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Protocol

from ..workflows.contracts import AdaptiveWorkflow
from .models import TaskLimits, TaskState


class TaskFactory(Protocol):
    def __call__(
        self,
        *,
        task_id: str | None,
        user_id: str,
        session_id: str,
        goal: str,
        entities: Mapping[str, Any] | None,
        limits: TaskLimits | None,
    ) -> TaskState:
        ...


@dataclass(frozen=True, slots=True)
class AgenticTaskSpec:
    task_type: str
    description: str
    workflow: AdaptiveWorkflow
    factory: TaskFactory
    version: str = "1"
    enabled: bool = True


class TaskRegistry:
    def __init__(self) -> None:
        self._specs: dict[tuple[str, str], AgenticTaskSpec] = {}

    def register(self, spec: AgenticTaskSpec) -> None:
        key = (spec.task_type, spec.version)
        if key in self._specs:
            raise ValueError(f"agentic task already registered: {spec.task_type}@{spec.version}")
        self._specs[key] = spec

    def resolve(self, task_type: str, version: str | None = None) -> AgenticTaskSpec | None:
        matches = [
            item
            for (name, item_version), item in self._specs.items()
            if name == task_type and (version is None or version == item_version) and item.enabled
        ]
        if not matches:
            return None
        return max(matches, key=lambda item: item.version)

    def available(self) -> tuple[AgenticTaskSpec, ...]:
        return tuple(item for item in self._specs.values() if item.enabled)


__all__ = ["AgenticTaskSpec", "TaskRegistry"]
