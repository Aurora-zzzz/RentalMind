"""Expose a bounded Agentic Task projection to the main model."""

from __future__ import annotations

import json

from ...runtime.messages import Message
from ..models import ContextBlock, ContextSensitivity
from ..provider import ProviderContext


class TaskContextProvider:
    name = "agentic_task"
    priority = 118
    token_budget = 1_600
    sensitivity = ContextSensitivity.PRIVATE

    def supports(self, context: ProviderContext) -> bool:
        return context.task_state is not None

    def collect(self, context: ProviderContext) -> ContextBlock:
        task = context.task_state
        assert task is not None
        content = (
            "Bounded Agentic Task context. Runtime owns execution. "
            "Choose only registered capabilities and use update_task only for the listed legal adaptations. "
            "Never silently change hard constraints. If adapting, return a structured action object "
            "with type=update_task, task_patch.current_constraints/soft_preferences, and reason:\n"
            + json.dumps(task.to_dict(), ensure_ascii=False, sort_keys=True)
        )
        return ContextBlock(
            source=self.name,
            content={"messages": (Message.system(content),)},
            priority=self.priority,
            estimated_tokens=max(1, len(content) // 4),
            sensitivity=self.sensitivity,
        )


__all__ = ["TaskContextProvider"]
