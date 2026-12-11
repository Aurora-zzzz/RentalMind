"""Project the current model-authored plan into the next turn."""

import json

from ...runtime.messages import Message
from ..models import ContextBlock, ContextSensitivity
from ..provider import ProviderContext


class PlanProvider:
    name = "plan"
    priority = 80
    token_budget = None
    sensitivity = ContextSensitivity.PRIVATE

    def supports(self, context: ProviderContext) -> bool:
        return bool(context.state.plan)

    def collect(self, context: ProviderContext) -> ContextBlock:
        text = "Current plan (advisory):\n" + json.dumps(context.state.plan, ensure_ascii=False)
        return ContextBlock(
            source=self.name,
            content={"messages": (Message.system(text),)},
            priority=self.priority,
            estimated_tokens=len(text) // 4,
            sensitivity=self.sensitivity,
        )
