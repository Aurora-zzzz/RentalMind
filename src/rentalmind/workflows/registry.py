"""Small registry shared by Runtime and task specifications."""

from __future__ import annotations

from ..tasks.models import TaskState
from .contracts import AdaptiveWorkflow


class WorkflowRegistry:
    def __init__(self) -> None:
        self._workflows: dict[str, AdaptiveWorkflow] = {}

    def register(self, workflow: AdaptiveWorkflow) -> None:
        if workflow.task_type in self._workflows:
            raise ValueError(f"workflow already registered: {workflow.task_type}")
        self._workflows[workflow.task_type] = workflow

    def resolve(self, task_type: str) -> AdaptiveWorkflow | None:
        return self._workflows.get(task_type)

    def for_task(self, task: TaskState) -> AdaptiveWorkflow:
        workflow = self.resolve(task.task_type)
        if workflow is None:
            raise ValueError(f"no workflow registered for task type: {task.task_type}")
        return workflow


__all__ = ["WorkflowRegistry"]
