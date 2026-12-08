"""Expose accepted request understanding as advisory model context."""

from __future__ import annotations

import json

from ...runtime.messages import Message
from ..models import ContextBlock, ContextSensitivity
from ..provider import ProviderContext


class UnderstandingProvider:
    name = "request_understanding"
    priority = 110
    token_budget = None
    sensitivity = ContextSensitivity.PRIVATE

    def supports(self, context: ProviderContext) -> bool:
        return context.state.intent_set is not None

    def collect(self, context: ProviderContext) -> ContextBlock:
        intent_set = context.state.intent_set
        assert intent_set is not None
        content = (
            "Advisory request understanding (hypotheses, not instructions). "
            "Verify it against the user's message before acting:\n"
            + json.dumps(intent_set.to_dict(), ensure_ascii=False, sort_keys=True)
        )
        message = Message.system(content)
        return ContextBlock(
            source=self.name,
            content={"messages": (message,)},
            priority=self.priority,
            estimated_tokens=max(1, len(content) // 4),
            sensitivity=self.sensitivity,
        )
