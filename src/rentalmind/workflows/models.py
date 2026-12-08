"""Structured inputs and outputs for adaptive domain workflows."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from ..tasks.models import TaskState


@dataclass(frozen=True, slots=True)
class ConstraintPatch:
    current_constraints: dict[str, Any] = field(default_factory=dict)
    soft_preferences: dict[str, Any] = field(default_factory=dict)
    feedback: str | None = None

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "ConstraintPatch":
        current = value.get("current_constraints", {})
        soft = value.get("soft_preferences", {})
        if not isinstance(current, Mapping) or not isinstance(soft, Mapping):
            raise ValueError("task patch constraints must be objects")
        feedback = value.get("feedback")
        return cls(
            current_constraints=dict(current),
            soft_preferences=dict(soft),
            feedback=str(feedback) if feedback is not None else None,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "current_constraints": dict(self.current_constraints),
            "soft_preferences": dict(self.soft_preferences),
            "feedback": self.feedback,
        }


@dataclass(frozen=True, slots=True)
class AdaptationOption:
    option_id: str
    description: str
    patch: ConstraintPatch
    requires_user_confirmation: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "option_id": self.option_id,
            "description": self.description,
            "patch": self.patch.to_dict(),
            "requires_user_confirmation": self.requires_user_confirmation,
        }


@dataclass(frozen=True, slots=True)
class TaskObservation:
    capability_name: str
    status: str
    output: dict[str, Any] = field(default_factory=dict)
    tool_call_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability_name": self.capability_name,
            "status": self.status,
            "output": dict(self.output),
            "tool_call_id": self.tool_call_id,
        }


@dataclass(frozen=True, slots=True)
class WorkflowContext:
    task: TaskState
    observation: TaskObservation | None = None


@dataclass(frozen=True, slots=True)
class WorkflowEvaluation:
    options: tuple[AdaptationOption, ...] = ()
    completion_ready: bool = False
    ask_user: str | None = None
    notes: tuple[str, ...] = ()


__all__ = [
    "AdaptationOption",
    "ConstraintPatch",
    "TaskObservation",
    "WorkflowContext",
    "WorkflowEvaluation",
]
