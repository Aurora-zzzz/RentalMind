from __future__ import annotations

import asyncio

from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.messages import Message
from rentalmind.runtime.events import EventType
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.messages import ToolCall
from rentalmind.runtime.state import RunLimits, RunStatus
from rentalmind.capabilities.registry import CapabilityRegistry
from rentalmind.tools.spec import ToolSpec
from tests.fixtures.test_tools import echo_tool


def make_registry() -> CapabilityRegistry:
    registry = CapabilityRegistry()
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
            Message.assistant(tool_calls=(
                ToolCall(id="budget-1", name="echo", arguments={"text": "x"}),
            ))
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
        return Message.assistant(tool_calls=(
            ToolCall(id=f"loop-{index}", name="echo", arguments={"text": "x"}),
        ))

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


def test_remaining_tool_budget_hint_preserves_system_and_hard_limit() -> None:
    from rentalmind.llm.serialization import serialize_anthropic_request

    # Three calls leave two, one more leaves one, then a parallel batch exceeds the budget.
    batches = ((0, 1, 2), (3,), (4, 5))
    llm = ScriptedFakeLLM(responses=[
        Message.assistant(tool_calls=tuple(ToolCall(f"call-{i}", "echo", {"text": str(i)}) for i in batch))
        for batch in batches
    ])
    runtime = Runtime(llm=llm, registry=make_registry(), system_prompt="Static instruction")
    result = asyncio.run(runtime.run(user_message="budget", limits=RunLimits(max_tool_calls=5)))

    assert len(llm.calls) == 3
    for call, expected in zip(llm.calls, (None, 2, 1), strict=True):
        hints = [m.content for m in call.messages if m.role == "user"
                 and isinstance(m.content, str) and m.content.startswith("Runtime budget reference:")]
        assert len(hints) == (0 if expected is None else 1)
        if expected is not None:
            assert f"{expected} tool call(s) remaining" in hints[0]
        payload = serialize_anthropic_request(messages=call.messages, context=call.context,
                                              model="mock", max_tokens=128)
        assert payload["system"] == "Static instruction"
    assert result.status == RunStatus.TERMINATED
    assert result.tool_calls == 5
    assert "maximum tool calls" in (result.error or "")
    events = runtime.event_log.for_run(result.run_id)
    assert sum(event.type == EventType.TOOL_CALL_STARTED for event in events) == 5

