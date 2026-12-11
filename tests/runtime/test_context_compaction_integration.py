from __future__ import annotations

import asyncio

from rentalmind.context.compaction_models import ContextBudget
from rentalmind.context.compactor import RunContextCompactor
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.messages import Message
from rentalmind.runtime.events import EventType
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.messages import ToolCall
from rentalmind.runtime.state import RunStatus
from rentalmind.capabilities.registry import CapabilityRegistry
from rentalmind.tools.spec import ToolSpec


def test_runtime_compacts_before_second_model_turn_without_mutating_transcript():
    registry = CapabilityRegistry()

    def long_tool(arguments, context):
        return {"text": "result-" + ("x" * 1_500)}

    registry.register(
        ToolSpec(
            name="long_tool",
            description="Return a long test result",
            input_schema={"type": "object"},
            handler=long_tool,
        )
    )

    def responder(messages, context, index):
        if index == 0:
            return Message.assistant(tool_calls=(
                ToolCall(id="call-1", name="long_tool", arguments={}),
            ))
        return Message.assistant("done")

    llm = ScriptedFakeLLM(responder=responder)
    runtime = Runtime(
        llm=llm,
        registry=registry,
        context_compactor=RunContextCompactor(
            budget=ContextBudget(
                context_window_tokens=700,
                response_reserve_tokens=40,
                safety_margin_tokens=20,
                soft_trigger_ratio=0.5,
                hard_trigger_ratio=0.8,
                min_recent_messages=2,
                max_recent_messages=2,
                max_tool_result_chars=300,
            )
        ),
    )

    result = asyncio.run(runtime.run(user_message="find something"))

    assert result.status == RunStatus.COMPLETED
    assert len(llm.calls) == 2
    assert any(message.role == "system" for message in llm.calls[1].messages)
    events = runtime.event_log.for_run(result.run_id)
    event_types = [event.type for event in events]
    assert EventType.CONTEXT_COMPACTION_STARTED in event_types
    assert EventType.CONTEXT_COMPACTION_COMPLETED in event_types
    assert EventType.CONTEXT_BUDGET_EXCEEDED not in event_types

