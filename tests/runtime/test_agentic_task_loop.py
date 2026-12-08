from __future__ import annotations

import asyncio

from rentalmind.app import build_application
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.events import EventType
from rentalmind.runtime.messages import ToolCall
from rentalmind.runtime.state import RunStatus


def test_runtime_runs_bounded_adaptive_rental_task() -> None:
    def responder(_messages, _context, index):
        if index == 0:
            return AgentAction.call_capability(
                ToolCall(
                    id="search-1",
                    name="search_rental_listings",
                    arguments={"district": "不存在区域", "max_rent": 5_000, "bedrooms": 2},
                )
            )
        if index == 1:
            return AgentAction.update_task(
                {"current_constraints": {"district": None}},
                reason="当前区域没有结果，扩大区域",
            )
        if index == 2:
            return AgentAction.call_capability(
                ToolCall(
                    id="search-2",
                    name="search_rental_listings",
                    arguments={"max_rent": 5_000, "bedrooms": 2},
                )
            )
        return AgentAction.final_answer("已完成两轮搜索，并说明了结果取舍")

    llm = ScriptedFakeLLM(responder=responder)
    assembly = build_application(llm=llm)
    result = asyncio.run(
        assembly.runtime.run(
            user_message="帮我找房，浦东预算5000，两室",
            user_id="task-user",
            session_id="task-session",
        )
    )

    assert result.status == RunStatus.COMPLETED
    assert result.task_id is not None
    assert result.task_status == "completed"
    task = assembly.task_store.load(result.task_id)
    assert task is not None
    assert task.search_round == 2
    assert task.adaptation_count == 1
    event_types = [event.type for event in assembly.runtime.event_log.for_run(result.run_id)]
    assert EventType.AGENTIC_TASK_STARTED in event_types
    assert EventType.TASK_OBSERVATION_RECORDED in event_types
    assert EventType.TASK_ADAPTATION_APPLIED in event_types
    assert EventType.AGENTIC_TASK_COMPLETED in event_types


def test_completed_task_can_be_reopened_by_task_id_in_a_new_run() -> None:
    first_runtime = build_application(
        llm=ScriptedFakeLLM(responses=[AgentAction.final_answer("初始方案")])
    )
    first = asyncio.run(
        first_runtime.runtime.run(
            user_message="帮我找房，浦东预算5000，两室",
            user_id="task-user",
            session_id="task-session",
        )
    )
    assert first.task_id is not None

    second_runtime = build_application(
        llm=ScriptedFakeLLM(responses=[AgentAction.final_answer("已按通勤偏好重新排序")]),
        task_store=first_runtime.task_store,
    )
    second = asyncio.run(
        second_runtime.runtime.run(
            user_message="更看重通勤，请重新排序",
            user_id="task-user",
            session_id="task-session",
            task_id=first.task_id,
        )
    )

    assert second.status == RunStatus.COMPLETED
    assert second.task_id == first.task_id
    task = first_runtime.task_store.load(first.task_id)
    assert task is not None
    assert "更看重通勤，请重新排序" in task.feedback
