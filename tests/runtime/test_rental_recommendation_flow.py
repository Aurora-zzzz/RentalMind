from __future__ import annotations

import asyncio

from rentalmind.app import build_application
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.events import EventType
from rentalmind.runtime.messages import ToolCall


def test_runtime_recommendation_then_save_decision_uses_current_session_state() -> None:
    def responder(messages, context, index):
        del context
        tool_messages = [message for message in messages if message.role == "tool"]
        if not tool_messages:
            return AgentAction.call_capability(
                ToolCall(
                    id="recommend-call",
                    name="recommend_rental_listings",
                    arguments={
                        "city": "上海",
                        "district": "浦东",
                        "budget_max": 6000,
                        "bedrooms": 2,
                    },
                )
            )
        if index == 1:
            result = tool_messages[-1].content
            assert result["status"] == "success"
            assert result["output"]["recommendations"][0]["alias"] == "A"
            return AgentAction.call_capability(
                ToolCall(
                    id="decision-call",
                    name="save_rental_listing_decision",
                    arguments={
                        "listing_ref": "A",
                        "action": "select",
                        "reason": "预算合适",
                    },
                )
            )
        assert tool_messages[-1].content["output"]["decision_saved"] is True
        return AgentAction.final_answer("已选择 A 房源")

    assembly = build_application(
        llm=ScriptedFakeLLM(responder=responder),
        memory_mode="none",
    )
    result = asyncio.run(
        assembly.runtime.run(
            user_message="推荐上海浦东两室，预算6000以内",
            user_id="recommend-user",
            session_id="recommend-session",
        )
    )

    assert result.final_message == "已选择 A 房源"
    state = asyncio.run(
        assembly.decision_store.get_context("recommend-user", "recommend-session")
    )
    assert state.selected == {"listing_id": "sh-pudong-001", "reason": "预算合适"}
    event_types = [event.type for event in assembly.runtime.event_log.for_run(result.run_id)]
    assert event_types.count(EventType.TOOL_RESULT_RECORDED) == 2


def test_recommendation_schema_explains_constraint_only_input() -> None:
    assembly = build_application(
        llm=ScriptedFakeLLM(responder=lambda messages, context, index: AgentAction.final_answer("done")),
        memory_mode="none",
    )
    schema = assembly.registry.resolve("recommend_rental_listings").to_model_schema()
    assert "search result objects" in schema["description"]
    assert "listings" not in schema["input_schema"]["properties"]
