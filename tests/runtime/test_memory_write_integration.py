from __future__ import annotations

import asyncio

from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.memory.config import MemoryConfig
from rentalmind.memory.repository import MemoryStores
from rentalmind.memory.writer import DefaultMemoryWriter
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.events import EventType
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.state import RunStatus
from rentalmind.tools.registry import ToolRegistry

from tests.memory.test_writer import _stores


def test_runtime_writes_memory_after_business_run_and_audits_terminal_events() -> None:
    async def scenario() -> None:
        stores, _, _, _, _ = _stores()
        writer = DefaultMemoryWriter(
            stores,
            config=MemoryConfig(
                working_max_items=10,
                working_compaction_threshold=10,
                working_keep_after_compaction=2,
            ),
        )
        runtime = Runtime(
            llm=ScriptedFakeLLM(
                responses=[AgentAction.final_answer("done")],
            ),
            registry=ToolRegistry(),
            memory_writer=writer,
        )

        result = await runtime.run(
            user_id="user-1",
            session_id="session-1",
            user_message="以后不考虑顶楼",
        )

        assert result.status is RunStatus.COMPLETED
        events = runtime.event_log.for_run(result.run_id)
        event_types = [event.type for event in events]
        assert EventType.RUN_COMPLETED in event_types
        assert EventType.MEMORY_WRITE_COMPLETED in event_types
        assert event_types.index(EventType.MEMORY_WRITE_COMPLETED) > event_types.index(
            EventType.RUN_COMPLETED
        )
        assert event_types[-1] == EventType.MEMORY_PROFILE_UPDATED

    asyncio.run(scenario())


class _FailingWriter:
    async def write(self, request):
        raise RuntimeError("memory backend unavailable")


def test_memory_write_failure_does_not_overwrite_business_result() -> None:
    async def scenario() -> None:
        runtime = Runtime(
            llm=ScriptedFakeLLM(
                responses=[AgentAction.final_answer("done")],
            ),
            registry=ToolRegistry(),
            memory_writer=_FailingWriter(),
        )

        result = await runtime.run(user_message="hello")

        assert result.status is RunStatus.COMPLETED
        assert result.final_message == "done"
        event_types = [event.type for event in runtime.event_log.for_run(result.run_id)]
        assert event_types.index(EventType.MEMORY_WRITE_FAILED) > event_types.index(
            EventType.RUN_COMPLETED
        )

    asyncio.run(scenario())

