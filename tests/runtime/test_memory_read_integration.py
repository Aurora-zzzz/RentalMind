from __future__ import annotations

import asyncio

from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.memory.models import MemoryQuery, MemoryReadResult, MemoryQueryPlan, ProfileDocument
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.events import EventType
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.state import RunStatus
from rentalmind.tools.registry import ToolRegistry


class _Reader:
    def __init__(self) -> None:
        self.queries: list[MemoryQuery] = []

    async def read(self, query: MemoryQuery) -> MemoryReadResult:
        self.queries.append(query)
        return MemoryReadResult(
            plan=MemoryQueryPlan(
                user_id=query.user_id,
                session_id=query.session_id,
                reason="test",
            ),
            profile=ProfileDocument(
                user_id=query.user_id,
                preferences=("地铁附近",),
            ),
        )


def test_runtime_reads_memory_once_and_reuses_it_for_model_turns() -> None:
    reader = _Reader()

    def responder(messages, context, index):
        if index == 0:
            assert any(
                message.role == "system" and "地铁附近" in str(message.content)
                for message in messages
            )
            return AgentAction.final_answer("done")
        raise AssertionError("the run should complete in one model turn")

    runtime = Runtime(
        llm=ScriptedFakeLLM(responder=responder),
        registry=ToolRegistry(),
        memory_reader=reader,
    )
    result = asyncio.run(
        runtime.run(
            user_id="user-1",
            session_id="session-1",
            user_message="帮我找房",
        )
    )

    assert result.status is RunStatus.COMPLETED
    assert len(reader.queries) == 1
    assert reader.queries[0].user_id == "user-1"
    event_types = [event.type for event in runtime.event_log.for_run(result.run_id)]
    assert EventType.MEMORY_READ_COMPLETED in event_types


class _FailingReader:
    async def read(self, query: MemoryQuery) -> MemoryReadResult:
        raise RuntimeError("backend down")


def test_memory_read_failure_is_audited_but_does_not_fail_run() -> None:
    runtime = Runtime(
        llm=ScriptedFakeLLM(responses=[AgentAction.final_answer("done")]),
        registry=ToolRegistry(),
        memory_reader=_FailingReader(),
    )

    result = asyncio.run(runtime.run(user_message="hello"))

    assert result.status is RunStatus.COMPLETED
    events = runtime.event_log.for_run(result.run_id)
    failure = next(event for event in events if event.type == EventType.MEMORY_READ_FAILED)
    assert failure.payload["error_type"] == "RuntimeError"
