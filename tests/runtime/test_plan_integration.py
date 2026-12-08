import asyncio

from rentalmind.app import build_application
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.events import EventType
from rentalmind.runtime.messages import ToolCall
from rentalmind.runtime.state import RunStatus
from rentalmind.planning.models import Plan, PlanStep, PlanStepStatus


def test_runtime_compiles_plan_and_updates_step_through_tool_result() -> None:
    def responder(messages, context, index):
        if index == 0:
            assert "planning" in context.provider_names
            return AgentAction.call_capability(
                ToolCall(
                    id="plan-search-1",
                    name="search_rental_listings",
                    arguments={"city": "上海", "district": "浦东"},
                )
            )
        assert any(message.role == "tool" for message in messages)
        return AgentAction.final_answer("已根据房源结果给出推荐")

    llm = ScriptedFakeLLM(responder=responder)
    assembly = build_application(llm=llm, memory_mode="none")
    result = asyncio.run(
        assembly.runtime.run(
            user_message="先查上海浦东房源，然后推荐合适的",
            session_id="plan-session",
            user_id="plan-user",
        )
    )

    assert result.status is RunStatus.COMPLETED
    events = assembly.runtime.event_log.for_run(result.run_id)
    event_types = [event.type for event in events]
    assert EventType.PLAN_CREATED in event_types
    assert event_types.count(EventType.PLAN_UPDATED) >= 2
    created = next(event for event in events if event.type == EventType.PLAN_CREATED)
    assert len(created.payload["plan"]["steps"]) == 2
    assert any(
        event.type == EventType.PLAN_UPDATED
        and any(step["status"] == "completed" for step in event.payload["plan"]["steps"])
        for event in events
    )


def test_runtime_accepts_only_valid_versioned_model_plan_update() -> None:
    plan = Plan(
        plan_id="model-plan",
        version=1,
        objective="Answer a compound request",
        steps=(
            PlanStep(
                step_id="step-1",
                objective="Answer the first goal",
                status=PlanStepStatus.READY,
            ),
        ),
    )
    llm = ScriptedFakeLLM(
        responses=[
            AgentAction.update_plan(plan.to_dict()),
            AgentAction.final_answer("done"),
        ]
    )
    assembly = build_application(llm=llm, memory_mode="none")
    result = asyncio.run(assembly.runtime.run(user_message="请先处理第一个目标"))

    assert result.status is RunStatus.COMPLETED
    events = assembly.runtime.event_log.for_run(result.run_id)
    assert any(event.type == EventType.PLAN_UPDATED for event in events)
    assert llm.calls[1].context.provider_names[:2] == ("transcript", "planning")
