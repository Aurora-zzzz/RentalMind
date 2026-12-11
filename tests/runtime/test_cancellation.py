from __future__ import annotations

import asyncio

from rentalmind.llm.protocol import ModelResponse
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.memory.models import MemoryWriteResult
from rentalmind.runtime.events import EventType
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.messages import Message
from rentalmind.runtime.messages import ToolCall
from rentalmind.runtime.state import RunStatus
from rentalmind.capabilities.registry import CapabilityRegistry
from rentalmind.tools.spec import ToolSpec


class _BlockingLLM:
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def respond(self, *, messages, context, options=None, purpose=None) -> ModelResponse:
        del messages, context, options
        self.started.set()
        await self.release.wait()
        raise AssertionError("the blocked model call should have been cancelled")


class _RecordingWriter:
    def __init__(self) -> None:
        self.calls = 0

    async def write(self, request) -> MemoryWriteResult:
        del request
        self.calls += 1
        return MemoryWriteResult(overall_status="skipped")


def test_runtime_cancellation_records_terminal_event_and_finishes_memory() -> None:
    async def scenario() -> None:
        llm = _BlockingLLM()
        writer = _RecordingWriter()
        runtime = Runtime(
            llm=llm,
            registry=CapabilityRegistry(),
            memory_writer=writer,
        )

        task = asyncio.create_task(runtime.run(user_message="cancel me"))
        await llm.started.wait()
        task.cancel()
        result = await task

        assert result.status is RunStatus.TERMINATED
        assert result.error == "run cancelled"
        assert writer.calls == 1
        event_types = [event.type for event in runtime.event_log.for_run(result.run_id)]
        assert EventType.BUDGET_EXCEEDED not in event_types
        assert EventType.RUN_TERMINATED in event_types
        assert EventType.MEMORY_WRITE_COMPLETED in event_types

    asyncio.run(scenario())


def test_wait_for_timeout_returns_terminated_run_after_runtime_finalization() -> None:
    async def scenario() -> None:
        llm = _BlockingLLM()
        runtime = Runtime(llm=llm, registry=CapabilityRegistry())

        result = await asyncio.wait_for(
            runtime.run(user_message="request timeout"),
            timeout=0.1,
        )

        assert result.status is RunStatus.TERMINATED
        assert result.error == "run cancelled"

    asyncio.run(scenario())


def test_cancellation_closes_an_inflight_tool_call_with_a_result_message() -> None:
    async def scenario() -> None:
        tool_started = asyncio.Event()
        release_tool = asyncio.Event()

        async def blocking_tool(arguments, context):
            del arguments, context
            tool_started.set()
            await release_tool.wait()
            return {"ok": True}

        registry = CapabilityRegistry()
        registry.register(
            ToolSpec(
                name="blocking",
                description="A blocking cancellation test tool",
                input_schema={"type": "object"},
                handler=blocking_tool,
            )
        )
        runtime = Runtime(
            llm=ScriptedFakeLLM(
                responses=[
                    Message.assistant(tool_calls=(
                        ToolCall(id="cancel-tool", name="blocking", arguments={}),
                    ))
                ]
            ),
            registry=registry,
        )

        task = asyncio.create_task(runtime.run(user_message="cancel tool"))
        await tool_started.wait()
        task.cancel()
        result = await task

        assert result.status is RunStatus.TERMINATED
        events = runtime.event_log.for_run(result.run_id)
        event_types = [event.type for event in events]
        assert EventType.TOOL_CALL_FAILED in event_types
        tool_result_events = [
            event for event in events if event.type == EventType.TOOL_RESULT_RECORDED
        ]
        assert tool_result_events[-1].payload["message"]["content"]["error"]["code"] == "cancelled"

    asyncio.run(scenario())
