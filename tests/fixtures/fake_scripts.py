"""Reusable Fake LLM responders."""

from __future__ import annotations

from typing import Any

from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.context import ContextSnapshot
from rentalmind.runtime.messages import Message, ToolCall


def call_then_answer(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    call_id: str = "call-1",
) -> Any:
    def responder(
        messages: tuple[Message, ...],
        context: ContextSnapshot,
        index: int,
    ) -> AgentAction:
        tool_messages = [message for message in messages if message.role == "tool"]
        if not tool_messages:
            return AgentAction.call_capability(
                ToolCall(id=call_id, name=tool_name, arguments=arguments)
            )
        return AgentAction.final_answer(
            f"tool returned: {tool_messages[-1].content}"
        )

    return responder

