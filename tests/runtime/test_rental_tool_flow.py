from __future__ import annotations

import asyncio

from rentalmind.app import build_application
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.events import EventType
from rentalmind.runtime.messages import Message, ToolCall


def test_rental_tool_result_is_canonical_input_to_next_model_turn() -> None:
    def responder(messages, context, index):
        del context, index
        tool_messages = [message for message in messages if message.role == "tool"]
        if not tool_messages:
            return AgentAction.call_capability(
                ToolCall(
                    id="rental-call",
                    name="search_rental_listings",
                    arguments={"city": "上海", "max_rent": 6000, "bedrooms": 2},
                )
            )
        result = tool_messages[-1].content
        assert isinstance(result, dict)
        assert result["status"] == "success"
        assert result["output"]["total_matches"] == 1
        return AgentAction.final_answer("根据房源结果生成回答")

    llm = ScriptedFakeLLM(responder=responder)
    assembly = build_application(llm=llm)
    result = asyncio.run(
        assembly.runtime.run(
            user_message="找上海两室，预算6000以内",
            user_id="test-user",
            session_id="test-session",
        )
    )

    assert result.final_message == "根据房源结果生成回答"
    second_turn_messages = llm.calls[1].messages
    tool_messages = [message for message in second_turn_messages if message.role == "tool"]
    assert len(tool_messages) == 1
    assert tool_messages[0].tool_call_id == "rental-call"
    event_types = [event.type for event in assembly.runtime.event_log.for_run(result.run_id)]
    assert EventType.TOOL_RESULT_RECORDED in event_types
    assert EventType.RUN_COMPLETED in event_types
