"""Validation of plans before Runtime accepts them."""

from __future__ import annotations

from dataclasses import dataclass

from ..capabilities.registry import CapabilityRegistry
from .models import Plan, PlanStepStatus


class PlanValidationError(ValueError):
    """The plan is structurally or operationally invalid."""


@dataclass(frozen=True, slots=True)
class PlanValidator:
    """Validate graph shape and capability references without executing anything."""

    require_known_capabilities: bool = True

    def validate(self, plan: Plan, *, registry: CapabilityRegistry | None = None) -> None:
        if plan.version <= 0:
            raise PlanValidationError("plan version must be positive")
        ids = {step.step_id for step in plan.steps}
        for step in plan.steps:
            missing = set(step.dependencies) - ids
            if missing:
                raise PlanValidationError(
                    f"step {step.step_id} depends on unknown steps: {sorted(missing)}"
                )
            if step.status == PlanStepStatus.RUNNING and len(
                [candidate for candidate in plan.steps if candidate.status == PlanStepStatus.RUNNING]
            ) > 1:
                raise PlanValidationError("a plan may have at most one running step")
            if registry is not None and self.require_known_capabilities:
                for name in step.candidate_capabilities:
                    if registry.resolve(name) is None:
                        raise PlanValidationError(
                            f"step {step.step_id} references unknown capability: {name}"
                        )
        self._validate_acyclic(plan)

    @staticmethod
    def _validate_acyclic(plan: Plan) -> None:
        dependencies = {step.step_id: set(step.dependencies) for step in plan.steps}
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(step_id: str) -> None:
            if step_id in visiting:
                raise PlanValidationError("plan dependencies must be acyclic")
            if step_id in visited:
                return
            visiting.add(step_id)
            for dependency in dependencies[step_id]:
                visit(dependency)
            visiting.remove(step_id)
            visited.add(step_id)

        for step_id in dependencies:
            visit(step_id)
