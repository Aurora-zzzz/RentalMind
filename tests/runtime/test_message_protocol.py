from __future__ import annotations

import asyncio

from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.messages import ToolCall
from rentalmind.runtime.state import RunStatus
from rentalmind.tools.registry import ToolRegistry
from rentalmind.tools.spec import ToolSpec
from tests.fixtures.test_tools import echo_tool


def test_assistant_tool_call_and_tool_result_share_call_id() -> None:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="echo",
            description="Echo test input",
            input_schema={"type": "object", "required": ["text"]},
            handler=echo_tool,
        )
    )

    def responder(messages, context, index):
        if index == 0:
            return AgentAction.call_capability(
                ToolCall(id="same-id", name="echo", arguments={"text": "x"})
            )
        assistant = next(message for message in messages if message.role == "assistant")
        tool = next(message for message in messages if message.role == "tool")
        assert assistant.tool_calls[0].id == "same-id"
        assert tool.tool_call_id == assistant.tool_calls[0].id
        return AgentAction.final_answer("protocol-ok")

    runtime = Runtime(llm=ScriptedFakeLLM(responder=responder), registry=registry)
    result = asyncio.run(runtime.run(user_message="test protocol"))

    assert result.status == RunStatus.COMPLETED

