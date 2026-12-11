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
from tests.fixtures.test_tools import echo_tool, failing_tool, slow_tool


def test_invalid_arguments_are_rejected_without_starting_tool() -> None:
    registry = CapabilityRegistry()
    registry.register(
        ToolSpec(
            name="echo",
            description="Echo test input",
            input_schema={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
            handler=echo_tool,
        )
    )

    def responder(messages, context, index):
        if index == 0:
            return Message.assistant(tool_calls=(
                ToolCall(id="invalid-1", name="echo", arguments={"text": 123}),
            ))
        assert messages[-1].content["status"] == "rejected"
        assert messages[-1].content["error"]["code"] == "invalid_arguments"
        assert messages[-1].content["error"]["details"]["repair_limit"] == 1
        assert messages[-1].content["error"]["details"]["type_errors"]["text"]["expected"] == "string"
        return Message.assistant("corrected")

    runtime = Runtime(llm=ScriptedFakeLLM(responder=responder), registry=registry)
    result = asyncio.run(runtime.run(user_message="invalid"))

    assert result.status == RunStatus.COMPLETED
    assert result.error is None
    event_types = [event.type for event in runtime.event_log.for_run(result.run_id)]
    assert EventType.TOOL_CALL_REJECTED in event_types
    assert EventType.TOOL_CALL_STARTED not in event_types


def test_repeated_invalid_arguments_exhaust_generic_failure_budget() -> None:
    registry = CapabilityRegistry()
    registry.register(
        ToolSpec(
            name="echo",
            description="Echo test input",
            input_schema={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
            handler=echo_tool,
        )
    )

    def responder(messages, context, index):
        del context, index
        return Message.assistant(tool_calls=(
            ToolCall(id=f"invalid-{len(messages)}", name="echo", arguments={"text": 123}),
        ))

    runtime = Runtime(llm=ScriptedFakeLLM(responder=responder), registry=registry)
    result = asyncio.run(runtime.run(user_message="invalid twice", limits=RunLimits(max_failed_tool_calls=2)))

    assert result.status == RunStatus.TERMINATED
    assert result.error == "maximum failed tool calls exceeded"
    events = runtime.event_log.for_run(result.run_id)
    assert sum(
        event.type == EventType.TOOL_CALL_REJECTED
        and event.payload.get("error") == "invalid_arguments"
        for event in events
    ) == 2
    assert EventType.BUDGET_EXCEEDED in [event.type for event in events]


def test_tool_failure_is_returned_as_structured_result() -> None:
    registry = CapabilityRegistry()
    registry.register(
        ToolSpec(
            name="fail",
            description="Always fail",
            input_schema={"type": "object"},
            handler=failing_tool,
        )
    )

    def responder(messages, context, index):
        if index == 0:
            return Message.assistant(tool_calls=(
                ToolCall(id="fail-1", name="fail", arguments={}),
            ))
        assert messages[-1].content["status"] == "error"
        assert messages[-1].content["error"]["code"] == "permanent"
        return Message.assistant("failure handled")

    runtime = Runtime(llm=ScriptedFakeLLM(responder=responder), registry=registry)
    result = asyncio.run(runtime.run(user_message="fail"))

    assert result.status == RunStatus.COMPLETED
    assert result.error is None
    event_types = [event.type for event in runtime.event_log.for_run(result.run_id)]
    assert EventType.TOOL_CALL_FAILED in event_types


def test_tool_timeout_is_returned_as_retryable_error() -> None:
    registry = CapabilityRegistry()
    registry.register(
        ToolSpec(
            name="slow",
            description="Slow test tool",
            input_schema={"type": "object"},
            handler=slow_tool,
            timeout_seconds=0.2,
        )
    )

    def responder(messages, context, index):
        if index == 0:
            return Message.assistant(tool_calls=(
                ToolCall(id="slow-1", name="slow", arguments={}),
            ))
        assert messages[-1].content["error"]["code"] == "timeout"
        assert messages[-1].content["error"]["retryable"] is True
        return Message.assistant("timeout handled")

    runtime = Runtime(llm=ScriptedFakeLLM(responder=responder), registry=registry)
    result = asyncio.run(
        runtime.run(
            user_message="slow",
            limits=RunLimits(default_tool_timeout_seconds=0.01),
        )
    )

    assert result.status == RunStatus.COMPLETED
    event_types = [event.type for event in runtime.event_log.for_run(result.run_id)]
    assert EventType.TOOL_CALL_FAILED in event_types


def test_retry_budget_is_enforced_for_retryable_tool_failures() -> None:
    registry = CapabilityRegistry()
    registry.register(
        ToolSpec(
            name="slow",
            description="Slow test tool",
            input_schema={"type": "object"},
            handler=slow_tool,
            timeout_seconds=0.2,
        )
    )

    def responder(messages, context, index):
        if index < 3:
            return Message.assistant(tool_calls=(
                ToolCall(
                    id=f"retry-{index}",
                    name="slow",
                    arguments={},
                ),
            ))
        assert messages[-1].content["error"]["code"] == "retry_budget_exceeded"
        return Message.assistant("retry limit handled")

    runtime = Runtime(llm=ScriptedFakeLLM(responder=responder), registry=registry)
    result = asyncio.run(
        runtime.run(
            user_message="retry",
            limits=RunLimits(
                default_tool_timeout_seconds=0.01,
                max_retries_per_tool=1,
            ),
        )
    )

    assert result.status == RunStatus.COMPLETED
    event_types = [event.type for event in runtime.event_log.for_run(result.run_id)]
    assert EventType.RETRY_SCHEDULED in event_types
    assert EventType.TOOL_CALL_REJECTED in event_types

