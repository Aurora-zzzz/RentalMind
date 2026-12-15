"""Current transcript provider."""

from __future__ import annotations

from ..models import ContextBlock, ContextSensitivity
from ..provider import ProviderContext


class TranscriptProvider:
    name = "transcript"
    # The transcript is the minimum viable model input. It must win over
    # advisory providers when the global context budget is tight.
    priority = 120
    token_budget = None
    sensitivity = ContextSensitivity.PRIVATE

    def supports(self, context: ProviderContext) -> bool:
        return True

    def collect(self, context: ProviderContext) -> ContextBlock:
        messages = context.state.messages if context.transcript_messages is None else context.transcript_messages
        estimated_tokens = max(
            1,
            sum(len(str(message.to_dict())) for message in messages) // 4,
        )
        return ContextBlock(
            source=self.name,
            content={"messages": messages},
            priority=self.priority,
            estimated_tokens=estimated_tokens,
            sensitivity=self.sensitivity,
        )

