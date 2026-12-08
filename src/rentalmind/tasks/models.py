"""Provider-neutral state for bounded, long-lived user tasks.

An Agentic Task is a domain aggregate, not another execution loop.  Runtime
is the only component allowed to persist transitions; this module only holds
immutable data and serialization helpers.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any, Mapping
from uuid import uuid4


class TaskStatus(StrEnum):
    CREATED = "created"
    ACTIVE = "active"
    WAITING_USER = "waiting_user"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class TaskLimits:
    max_search_rounds: int = 3
    max_adaptations: int = 3
    max_observations: int = 12

    def __post_init__(self) -> None:
        if self.max_search_rounds <= 0:
            raise ValueError("max_search_rounds must be positive")
        if self.max_adaptations < 0:
            raise ValueError("max_adaptations must not be negative")
        if self.max_observations <= 0:
            raise ValueError("max_observations must be positive")

    def to_dict(self) -> dict[str, int]:
        return {
            "max_search_rounds": self.max_search_rounds,
            "max_adaptations": self.max_adaptations,
            "max_observations": self.max_observations,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any] | None) -> "TaskLimits":
        raw = value or {}
        return cls(
            max_search_rounds=int(raw.get("max_search_rounds", 3)),
            max_adaptations=int(raw.get("max_adaptations", 3)),
            max_observations=int(raw.get("max_observations", 12)),
        )


@dataclass(frozen=True, slots=True)
class TaskState:
    """Long-lived goal state referenced by one or more Runtime Runs."""

    task_id: str
    task_type: str
    user_id: str
    session_id: str
    goal: str
    hard_constraints: dict[str, Any] = field(default_factory=dict)
    soft_preferences: dict[str, Any] = field(default_factory=dict)
    current_constraints: dict[str, Any] = field(default_factory=dict)
    candidate_refs: tuple[str, ...] = ()
    observations: tuple[dict[str, Any], ...] = ()
    workflow_options: tuple[dict[str, Any], ...] = ()
    feedback: tuple[str, ...] = ()
    search_round: int = 0
    adaptation_count: int = 0
    status: TaskStatus = TaskStatus.CREATED
    completion_condition: str = "The user has a defensible rental shortlist or a clear explanation of the trade-offs."
    limits: TaskLimits = field(default_factory=TaskLimits)
    version: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        *,
        task_type: str,
        user_id: str,
        session_id: str,
        goal: str,
        hard_constraints: Mapping[str, Any] | None = None,
        soft_preferences: Mapping[str, Any] | None = None,
        current_constraints: Mapping[str, Any] | None = None,
        limits: TaskLimits | None = None,
        task_id: str | None = None,
    ) -> "TaskState":
        if not task_type.strip():
            raise ValueError("task_type must not be empty")
        if not user_id.strip() or not session_id.strip():
            raise ValueError("task user_id/session_id must not be empty")
        if not goal.strip():
            raise ValueError("task goal must not be empty")
        return cls(
            task_id=task_id or str(uuid4()),
            task_type=task_type,
            user_id=user_id,
            session_id=session_id,
            goal=goal,
            hard_constraints=dict(hard_constraints or {}),
            soft_preferences=dict(soft_preferences or {}),
            current_constraints=dict(current_constraints or {}),
            status=TaskStatus.ACTIVE,
            limits=limits or TaskLimits(),
        )

    def with_status(self, status: TaskStatus) -> "TaskState":
        return replace(self, status=status, version=self.version + 1)

    def with_feedback(self, message: str) -> "TaskState":
        if not message.strip():
            return self
        return replace(
            self,
            feedback=self.feedback + (message.strip(),),
            status=TaskStatus.ACTIVE,
            version=self.version + 1,
        )

    def with_observation(
        self,
        observation: Mapping[str, Any],
        *,
        options: tuple[Mapping[str, Any], ...] = (),
        candidate_refs: tuple[str, ...] | None = None,
        search_round_increment: int = 0,
    ) -> "TaskState":
        observations = self.observations + (dict(observation),)
        if len(observations) > self.limits.max_observations:
            observations = observations[-self.limits.max_observations :]
        return replace(
            self,
            observations=observations,
            workflow_options=tuple(dict(item) for item in options),
            candidate_refs=(
                tuple(candidate_refs)
                if candidate_refs is not None
                else self.candidate_refs
            ),
            search_round=self.search_round + search_round_increment,
            version=self.version + 1,
        )

    def with_adaptation(
        self,
        *,
        current_constraints: Mapping[str, Any],
        soft_preferences: Mapping[str, Any] | None = None,
    ) -> "TaskState":
        return replace(
            self,
            current_constraints=dict(current_constraints),
            soft_preferences=(
                dict(soft_preferences)
                if soft_preferences is not None
                else self.soft_preferences
            ),
            workflow_options=(),
            adaptation_count=self.adaptation_count + 1,
            status=TaskStatus.ACTIVE,
            version=self.version + 1,
        )

    def with_workflow_options(
        self,
        options: tuple[Mapping[str, Any], ...],
    ) -> "TaskState":
        return replace(
            self,
            workflow_options=tuple(dict(item) for item in options),
            version=self.version + 1,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "task_type": self.task_type,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "goal": self.goal,
            "hard_constraints": dict(self.hard_constraints),
            "soft_preferences": dict(self.soft_preferences),
            "current_constraints": dict(self.current_constraints),
            "candidate_refs": list(self.candidate_refs),
            "observations": [dict(item) for item in self.observations],
            "workflow_options": [dict(item) for item in self.workflow_options],
            "feedback": list(self.feedback),
            "search_round": self.search_round,
            "adaptation_count": self.adaptation_count,
            "status": self.status.value,
            "completion_condition": self.completion_condition,
            "limits": self.limits.to_dict(),
            "version": self.version,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "TaskState":
        def _dict(name: str) -> dict[str, Any]:
            raw = value.get(name, {})
            if not isinstance(raw, Mapping):
                raise ValueError(f"task {name} must be an object")
            return dict(raw)

        def _tuple_dict(name: str) -> tuple[dict[str, Any], ...]:
            raw = value.get(name, ())
            if not isinstance(raw, (list, tuple)):
                raise ValueError(f"task {name} must be an array")
            return tuple(dict(item) for item in raw if isinstance(item, Mapping))

        return cls(
            task_id=str(value.get("task_id", "")),
            task_type=str(value.get("task_type", "")),
            user_id=str(value.get("user_id", "anonymous")),
            session_id=str(value.get("session_id", "default")),
            goal=str(value.get("goal", "")),
            hard_constraints=_dict("hard_constraints"),
            soft_preferences=_dict("soft_preferences"),
            current_constraints=_dict("current_constraints"),
            candidate_refs=tuple(str(item) for item in value.get("candidate_refs", ())),
            observations=_tuple_dict("observations"),
            workflow_options=_tuple_dict("workflow_options"),
            feedback=tuple(str(item) for item in value.get("feedback", ())),
            search_round=int(value.get("search_round", 0)),
            adaptation_count=int(value.get("adaptation_count", 0)),
            status=TaskStatus(str(value.get("status", TaskStatus.CREATED.value))),
            completion_condition=str(
                value.get(
                    "completion_condition",
                    "The user has a defensible rental shortlist or a clear explanation of the trade-offs.",
                )
            ),
            limits=TaskLimits.from_dict(value.get("limits")),
            version=int(value.get("version", 1)),
            metadata=_dict("metadata"),
        )


__all__ = ["TaskLimits", "TaskState", "TaskStatus"]
