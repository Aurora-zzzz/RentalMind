"""Expose an accepted Plan as advisory context to the main model."""

from __future__ import annotations

import json

from ...runtime.messages import Message
from ..models import ContextBlock, ContextSensitivity
from ..provider import ProviderContext


class PlanningProvider:
    name = "planning"
    priority = 115
    token_budget = 1_000
    sensitivity = ContextSensitivity.PRIVATE

    def supports(self, context: ProviderContext) -> bool:
        return context.state.plan is not None

    def collect(self, context: ProviderContext) -> ContextBlock:
        plan = context.state.plan
        assert plan is not None
        content = (
            "Advisory execution plan (Runtime still owns execution). "
            "Choose only registered capabilities and verify the user's message:\n"
            + json.dumps(plan.to_dict(), ensure_ascii=False, sort_keys=True)
        )
        return ContextBlock(
            source=self.name,
            content={"messages": (Message.system(content),)},
            priority=self.priority,
            estimated_tokens=max(1, len(content) // 4),
            sensitivity=self.sensitivity,
        )
