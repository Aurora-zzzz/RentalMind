"""Provider-neutral plan data models.

A plan describes *what* still has to be achieved.  It does not contain Tool
instances and it is not an execution loop.  Runtime owns the accepted copy
and changes it only by appending PlanCreated/PlanUpdated events.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any, Mapping


class PlanStepStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    COMPLETED = "completed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class PlanStep:
    step_id: str
    objective: str
    input_requirements: tuple[str, ...] = ()
    candidate_capabilities: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    completion_condition: str = "The objective is satisfied."
    status: PlanStepStatus = PlanStepStatus.PENDING

    def __post_init__(self) -> None:
        if not self.step_id.strip():
            raise ValueError("plan step_id must not be empty")
        if not self.objective.strip():
            raise ValueError("plan step objective must not be empty")
        if not self.completion_condition.strip():
            raise ValueError("plan step completion_condition must not be empty")
        if self.step_id in self.dependencies:
            raise ValueError("plan step cannot depend on itself")

    def with_status(self, status: PlanStepStatus) -> "PlanStep":
        return replace(self, status=status)

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "objective": self.objective,
            "input_requirements": list(self.input_requirements),
            "candidate_capabilities": list(self.candidate_capabilities),
            "dependencies": list(self.dependencies),
            "completion_condition": self.completion_condition,
            "status": self.status.value,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "PlanStep":
        return cls(
            step_id=str(value.get("step_id", "")),
            objective=str(value.get("objective", "")),
            input_requirements=_string_tuple(value.get("input_requirements", ()), "input_requirements"),
            candidate_capabilities=_string_tuple(
                value.get("candidate_capabilities", ()), "candidate_capabilities"
            ),
            dependencies=_string_tuple(value.get("dependencies", ()), "dependencies"),
            completion_condition=str(
                value.get("completion_condition", "The objective is satisfied.")
            ),
            status=PlanStepStatus(str(value.get("status", PlanStepStatus.PENDING.value))),
        )


@dataclass(frozen=True, slots=True)
class Plan:
    plan_id: str
    version: int
    objective: str
    steps: tuple[PlanStep, ...]
    global_constraints: tuple[str, ...] = ()
    completion_condition: str = "All required steps are completed."

    def __post_init__(self) -> None:
        if not self.plan_id.strip():
            raise ValueError("plan_id must not be empty")
        if self.version <= 0:
            raise ValueError("plan version must be positive")
        if not self.objective.strip():
            raise ValueError("plan objective must not be empty")
        if not self.steps:
            raise ValueError("plan must contain at least one step")
        if not self.completion_condition.strip():
            raise ValueError("plan completion_condition must not be empty")
        ids = [step.step_id for step in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError("plan step IDs must be unique")

    @property
    def current_step(self) -> PlanStep | None:
        for step in self.steps:
            if step.status in {PlanStepStatus.RUNNING, PlanStepStatus.READY}:
                return step
        return next((step for step in self.steps if step.status == PlanStepStatus.PENDING), None)

    def step_for_capability(self, capability_name: str) -> PlanStep | None:
        """Return the first unfinished step that admits a capability."""

        for step in self.steps:
            if step.status in {
                PlanStepStatus.COMPLETED,
                PlanStepStatus.BLOCKED,
                PlanStepStatus.SKIPPED,
            }:
                continue
            if capability_name in step.candidate_capabilities:
                return step
        return None

    def with_steps(self, steps: tuple[PlanStep, ...]) -> "Plan":
        return replace(self, version=self.version + 1, steps=steps)

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "version": self.version,
            "objective": self.objective,
            "steps": [step.to_dict() for step in self.steps],
            "global_constraints": list(self.global_constraints),
            "completion_condition": self.completion_condition,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "Plan":
        raw_steps = value.get("steps", ())
        if not isinstance(raw_steps, (list, tuple)):
            raise ValueError("plan steps must be an array")
        return cls(
            plan_id=str(value.get("plan_id", "")),
            version=int(value.get("version", 0)),
            objective=str(value.get("objective", "")),
            steps=tuple(PlanStep.from_dict(item) for item in raw_steps),
            global_constraints=_string_tuple(
                value.get("global_constraints", ()), "global_constraints"
            ),
            completion_condition=str(
                value.get("completion_condition", "All required steps are completed.")
            ),
        )


def _string_tuple(value: object, field_name: str) -> tuple[str, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise ValueError(f"{field_name} must be an array")
    return tuple(str(item) for item in value)
