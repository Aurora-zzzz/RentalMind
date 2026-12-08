from __future__ import annotations

import asyncio

from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.events import EventType
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.messages import ToolCall
from rentalmind.runtime.state import RunStatus
from rentalmind.tools.registry import ToolRegistry
from rentalmind.tools.spec import ToolSpec
from tests.fixtures.test_tools import echo_tool


def test_tool_result_returns_to_next_model_turn_and_completes() -> None:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="echo",
            description="Echo test input",
            input_schema={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
                "additionalProperties": False,
            },
            handler=echo_tool,
        )
    )

    def responder(messages, context, index):
        if not any(message.role == "tool" for message in messages):
            return AgentAction.call_capability(
                ToolCall(id="call-1", name="echo", arguments={"text": "hello"})
            )
        tool_message = next(message for message in messages if message.role == "tool")
        assert tool_message.tool_call_id == "call-1"
        assert tool_message.content["status"] == "success"
        assert tool_message.content["output"]["echo"] == "hello"
        return AgentAction.final_answer("done")

    llm = ScriptedFakeLLM(responder=responder)
    runtime = Runtime(llm=llm, registry=registry)

    result = asyncio.run(runtime.run(user_message="say hello"))

    assert result.status == RunStatus.COMPLETED
    assert result.final_message == "done"
    assert result.iterations == 2
    assert result.tool_calls == 1
    assert len(llm.calls) == 2

    events = runtime.event_log.for_run(result.run_id)
    event_types = [event.type for event in events]
    assert event_types == [
        EventType.RUN_CREATED,
        EventType.RUN_STARTED,
        EventType.USER_MESSAGE_APPENDED,
        EventType.REQUEST_COMPLEXITY_CLASSIFIED,
        EventType.CONTEXT_SNAPSHOT_CREATED,
        EventType.CAPABILITY_CANDIDATES_RESOLVED,
        EventType.MODEL_TURN_STARTED,
        EventType.MODEL_CALL_COMPLETED,
        EventType.ASSISTANT_RESPONSE_RECORDED,
        EventType.RUNTIME_DECISION_RECORDED,
        EventType.CAPABILITY_SELECTION_RECORDED,
        EventType.TOOL_CALL_REQUESTED,
        EventType.TOOL_CALL_STARTED,
        EventType.TOOL_CALL_COMPLETED,
        EventType.TOOL_RESULT_RECORDED,
        EventType.CONTEXT_SNAPSHOT_CREATED,
        EventType.CAPABILITY_CANDIDATES_RESOLVED,
        EventType.MODEL_TURN_STARTED,
        EventType.MODEL_CALL_COMPLETED,
        EventType.ASSISTANT_RESPONSE_RECORDED,
        EventType.RUNTIME_DECISION_RECORDED,
        EventType.RUN_COMPLETED,
    ]


def test_multiple_tool_calls_from_one_model_turn_execute_sequentially() -> None:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="echo",
            description="Echo test input",
            input_schema={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
                "additionalProperties": False,
            },
            handler=echo_tool,
        )
    )

    def responder(messages, context, index):
        del context
        if index == 0:
            return AgentAction.call_capability(
                ToolCall(id="call-1", name="echo", arguments={"text": "one"}),
                ToolCall(id="call-2", name="echo", arguments={"text": "two"}),
            )

        assistant = next(message for message in messages if message.role == "assistant")
        tool_messages = [message for message in messages if message.role == "tool"]
        assert [call.id for call in assistant.tool_calls] == ["call-1", "call-2"]
        assert [message.tool_call_id for message in tool_messages] == [
            "call-1",
            "call-2",
        ]
        assert [message.content["output"]["echo"] for message in tool_messages] == [
            "one",
            "two",
        ]
        return AgentAction.final_answer("done")

    llm = ScriptedFakeLLM(responder=responder)
    runtime = Runtime(llm=llm, registry=registry)

    result = asyncio.run(runtime.run(user_message="echo both"))

    assert result.status == RunStatus.COMPLETED
    assert result.final_message == "done"
    assert result.iterations == 2
    assert result.tool_calls == 2
    assert len(llm.calls) == 2

    events = runtime.event_log.for_run(result.run_id)
    event_types = [event.type for event in events]
    assert event_types.count(EventType.TOOL_CALL_REQUESTED) == 2
    assert event_types.count(EventType.TOOL_CALL_COMPLETED) == 2
    assert event_types.count(EventType.TOOL_RESULT_RECORDED) == 2


def test_equivalent_successful_tool_call_is_rejected_without_reexecution() -> None:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="echo",
            description="Echo test input",
            input_schema={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
                "additionalProperties": False,
            },
            handler=echo_tool,
        )
    )

    def responder(messages, context, index):
        del context
        tool_messages = [message for message in messages if message.role == "tool"]
        if not tool_messages:
            return AgentAction.call_capability(
                ToolCall(id="call-1", name="echo", arguments={"text": "same"})
            )
        if tool_messages[-1].content.get("status") == "rejected":
            return AgentAction.final_answer("duplicate was blocked")
        return AgentAction.call_capability(
            ToolCall(id=f"call-{index + 1}", name="echo", arguments={"text": "same"})
        )

    runtime = Runtime(llm=ScriptedFakeLLM(responder=responder), registry=registry)
    result = asyncio.run(runtime.run(user_message="repeat safely"))

    assert result.status == RunStatus.COMPLETED
    assert result.tool_calls == 1
    events = runtime.event_log.for_run(result.run_id)
    rejected = [
        event
        for event in events
        if event.type == EventType.TOOL_CALL_REJECTED
    ]
    assert len(rejected) == 1
    assert rejected[0].payload["error"] == "duplicate_tool_call"

