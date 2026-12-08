from __future__ import annotations

import asyncio

from rentalmind.evaluation.planning_strategies import apply_planning_arm
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.events import EventType
from rentalmind.runtime.loop import Runtime
from rentalmind.tools.registry import ToolRegistry


def _event_types(runtime: Runtime, run_id: str) -> list[str]:
    return [event.type for event in runtime.event_log.for_run(run_id)]


def test_default_complexity_gate_is_not_replaced() -> None:
    runtime = Runtime(
        llm=ScriptedFakeLLM(responses=[AgentAction.final_answer("ok")]),
        registry=ToolRegistry(),
    )
    original = runtime.complexity_classifier

    apply_planning_arm(runtime, "complexity_gate")

    assert runtime.complexity_classifier is original


def test_always_understand_enters_bounded_prepass_for_simple_request() -> None:
    runtime = Runtime(
        llm=ScriptedFakeLLM(responses=[AgentAction.final_answer("ok")]),
        registry=ToolRegistry(),
    )
    apply_planning_arm(runtime, "always_understand")

    result = asyncio.run(runtime.run(user_message="请问今天是星期几"))
    event_types = _event_types(runtime, result.run_id)

    assert EventType.REQUEST_UNDERSTANDING_COMPLETED in event_types


def test_direct_no_plan_skips_prepass_for_complex_request() -> None:
    runtime = Runtime(
        llm=ScriptedFakeLLM(responses=[AgentAction.final_answer("ok")]),
        registry=ToolRegistry(),
    )
    apply_planning_arm(runtime, "direct_no_plan")

    result = asyncio.run(runtime.run(user_message="先查房源，然后比较价格"))
    event_types = _event_types(runtime, result.run_id)

    assert result.status.value == "completed"
    assert EventType.REQUEST_UNDERSTANDING_STARTED not in event_types
    assert EventType.REQUEST_UNDERSTANDING_COMPLETED not in event_types
    assert EventType.PLAN_CREATED not in event_types
