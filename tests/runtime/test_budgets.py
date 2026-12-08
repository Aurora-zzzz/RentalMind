from __future__ import annotations

import asyncio

from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.events import EventType
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.messages import ToolCall
from rentalmind.runtime.state import RunLimits, RunStatus
from rentalmind.tools.registry import ToolRegistry
from rentalmind.tools.spec import ToolSpec
from tests.fixtures.test_tools import echo_tool


def make_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="echo",
            description="Echo test input",
            input_schema={"type": "object", "required": ["text"]},
            handler=echo_tool,
        )
    )
    return registry


def test_tool_budget_terminates_before_execution() -> None:
    llm = ScriptedFakeLLM(
        responses=[
            AgentAction.call_capability(
                ToolCall(id="budget-1", name="echo", arguments={"text": "x"})
            )
        ]
    )
    runtime = Runtime(llm=llm, registry=make_registry())
    result = asyncio.run(
        runtime.run(
            user_message="budget",
            limits=RunLimits(max_tool_calls=0),
        )
    )

    assert result.status == RunStatus.TERMINATED
    assert result.tool_calls == 0
    event_types = [event.type for event in runtime.event_log.for_run(result.run_id)]
    assert EventType.BUDGET_EXCEEDED in event_types
    assert EventType.RUN_TERMINATED in event_types
    assert EventType.TOOL_CALL_STARTED not in event_types


def test_maximum_iterations_terminates_before_next_model_call() -> None:
    def responder(messages, context, index):
        return AgentAction.call_capability(
            ToolCall(id=f"loop-{index}", name="echo", arguments={"text": "x"})
        )

    llm = ScriptedFakeLLM(responder=responder)
    runtime = Runtime(llm=llm, registry=make_registry())
    result = asyncio.run(
        runtime.run(
            user_message="loop",
            limits=RunLimits(max_iterations=1),
        )
    )

    assert result.status == RunStatus.TERMINATED
    assert result.iterations == 1
    assert len(llm.calls) == 1
    assert "maximum model iterations" in (result.error or "")

