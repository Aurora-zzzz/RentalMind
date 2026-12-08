"""Protocol for bounded, non-looping adaptive workflows."""

from __future__ import annotations

from typing import Protocol

from ..tasks.models import TaskState
from .models import ConstraintPatch, TaskObservation, WorkflowContext, WorkflowEvaluation


class AdaptiveWorkflow(Protocol):
    task_type: str
    allowed_capabilities: tuple[str, ...]

    def evaluate(self, context: WorkflowContext) -> WorkflowEvaluation:
        """Turn one observed result into bounded options for Runtime/model."""

    def apply_patch(
        self,
        task: TaskState,
        patch: ConstraintPatch,
        *,
        reason: str,
    ) -> TaskState:
        """Validate and apply one model-selected task patch."""

    def observe(
        self,
        task: TaskState,
        observation: TaskObservation,
    ) -> tuple[TaskState, WorkflowEvaluation]:
        """Project one Tool result; never execute another capability."""


__all__ = ["AdaptiveWorkflow"]
