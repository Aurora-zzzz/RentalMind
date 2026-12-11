from __future__ import annotations

import asyncio

from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.messages import Message
from rentalmind.runtime.events import EventType
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.messages import ToolCall
from rentalmind.runtime.reducer import StateReducer
from rentalmind.runtime.state import RunState, RunStatus
from rentalmind.capabilities.registry import CapabilityRegistry
from rentalmind.tools.spec import ToolSpec
from tests.fixtures.test_tools import echo_tool


def test_event_log_replays_to_the_same_terminal_state() -> None:
    registry = CapabilityRegistry()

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
            return Message.assistant(tool_calls=(
                ToolCall(id="replay-1", name="echo", arguments={"text": "replay"}),
            ))
        return Message.assistant("replayed")

    runtime = Runtime(llm=ScriptedFakeLLM(responder=responder), registry=registry)
    result = asyncio.run(runtime.run(user_message="replay"))
    events = runtime.event_log.for_run(result.run_id)

    first_event = events[0]
    initial = RunState(
        run_id=first_event.run_id,
        session_id=first_event.session_id,
        original_user_message="replay",
    )
    state = initial
    reducer = StateReducer()
    for event in events:
        state = reducer.apply(state, event)

    assert state.status == RunStatus.COMPLETED
    assert state.final_message == result.final_message
    assert state.iteration_count == result.iterations
    assert state.tool_call_count == result.tool_calls
    assert state.last_event_seq == result.last_event_seq
    assert state.messages[-1].role == "assistant"

