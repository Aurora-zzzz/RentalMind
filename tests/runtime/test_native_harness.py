import asyncio
import json

import pytest

from rentalmind.capabilities.registry import CapabilityRegistry
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.llm.serialization import serialize_anthropic_request
from rentalmind.runtime.events import EventType
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.messages import Message, ToolCall
from rentalmind.runtime.state import RunLimits, RunState, RunStatus
from rentalmind.runtime.subagent import ParallelSubAgentRunner
from rentalmind.tools.spec import ToolSpec


def test_dynamic_plan_wait_and_resume_with_complete_tool_results():
    async def scenario():
        llm = ScriptedFakeLLM(responses=[
            Message.assistant("Checking", tool_calls=(
                ToolCall("plan", "update_plan", {"steps": [
                    {"id": "1", "title": "Check inputs", "status": "in_progress"},
                ]}),
                ToolCall("ask", "ask_user", {"question": "Which one?", "options": ["A", "B"]}),
                ToolCall("skipped", "update_plan", {"steps": []}),
            )),
            Message.assistant("Done"),
        ])
        runtime = Runtime(llm=llm, registry=CapabilityRegistry())
        first = await runtime.run(user_message="Start", limits=RunLimits(max_iterations=2))
        assert first.status is RunStatus.WAITING_USER
        events = runtime.event_log.for_run(first.run_id)
        assert events[-1].type == EventType.RUN_WAITING_FOR_USER
        assert [event.payload["message"]["tool_call_id"] for event in events
                if event.type == EventType.TOOL_RESULT_RECORDED] == ["plan", "ask", "skipped"]
        restarted = Runtime(
            llm=llm, registry=CapabilityRegistry(), event_log=runtime.event_log,
            snapshot_store=runtime.snapshot_store, active_run_store=runtime.active_run_store,
        )
        final = await restarted.resume(
            run_id=first.run_id, user_message="A", session_id="default", user_id="anonymous",
        )
        assert final.status is RunStatus.COMPLETED and final.iterations == 2
        assert any(message.role == "user" and "Check inputs" in message.content
                   for message in llm.calls[-1].messages)
        request = serialize_anthropic_request(messages=llm.calls[-1].messages,
                                              context=llm.calls[-1].context, model="fake", max_tokens=100)
        tool_results = next(item["content"] for item in request["messages"]
                            if isinstance(item["content"], list) and item["content"][0]["type"] == "tool_result")
        assert [item["type"] for item in tool_results] == ["tool_result", "tool_result", "tool_result", "text"]
        assert [item["tool_use_id"] for item in tool_results[:-1]] == ["plan", "ask", "skipped"]
        assert tool_results[-1]["text"] == "A"
        assert [item["role"] for item in request["messages"]] == ["user", "assistant", "user"]

    asyncio.run(scenario())


def test_restart_closes_inflight_call_but_leaves_leased_run_untouched():
    runtime = Runtime(llm=ScriptedFakeLLM(responses=[]), registry=CapabilityRegistry())
    state = RunState.create(user_message="start")
    state = runtime._emit(state, EventType.RUN_CREATED, {"original_user_message": "start"})
    state = runtime._emit(state, EventType.RUN_STARTED, {})
    call = ToolCall("inflight", "lookup", {})
    state = runtime._emit(state, EventType.ASSISTANT_RESPONSE_RECORDED, {
        "message": Message.assistant(tool_calls=(call,)).to_dict(),
    })
    runtime._emit(state, EventType.TOOL_CALL_REQUESTED, {"tool_call_id": call.id, "tool_name": call.name})
    assert runtime.run_lock.acquire(state.run_id)
    assert runtime.recover_orphaned_runs() == 0
    runtime.run_lock.release(state.run_id)
    assert runtime.recover_orphaned_runs() == 1
    restored = runtime.recovery.restore(state.run_id)
    assert restored.status is RunStatus.TERMINATED
    assert restored.active_tool_call_ids == ()
    assert [message.tool_call_id for message in restored.messages if message.role == "tool"] == [call.id]


def test_images_reach_model_but_only_safe_metadata_reaches_persistence():
    data = "SGVsbG9JbWFnZQ=="
    url = "https://example.com/private-image?token=opaque"
    blocks = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}},
        {"type": "image", "source": {"type": "url", "url": url}},
    ]
    llm = ScriptedFakeLLM(responses=[Message.assistant("Seen")])
    runtime = Runtime(llm=llm, registry=CapabilityRegistry())
    result = asyncio.run(runtime.run(user_message=blocks))
    assert result.status is RunStatus.COMPLETED
    request = serialize_anthropic_request(messages=llm.calls[0].messages,
                                          context=llm.calls[0].context, model="fake", max_tokens=100)
    assert request["messages"][-1]["content"] == blocks
    snapshot = runtime.snapshot_store.load(result.run_id)
    persisted = json.dumps([snapshot.to_dict(), *[event.to_dict()
                                                  for event in runtime.event_log.for_run(result.run_id)]])
    assert data not in persisted and url not in persisted
    assert "source_type=base64" in persisted and "mime_type=image/png" in persisted


def test_invalid_event_never_persists_and_subscription_observes_committed_event():
    async def scenario():
        runtime = Runtime(llm=ScriptedFakeLLM(responses=[]), registry=CapabilityRegistry())
        state = RunState.create(user_message="start")
        with pytest.raises(ValueError):
            runtime._emit(state, EventType.RUN_COMPLETED, {"final_message": "invalid"})
        assert runtime.event_log.for_run(state.run_id) == ()
        subscription = runtime.subscribe(state.run_id)
        pending = asyncio.create_task(anext(subscription))
        await asyncio.sleep(0)
        created = runtime._emit(state, EventType.RUN_CREATED, {})
        event = await asyncio.wait_for(pending, 1)
        assert runtime.event_log.for_run(state.run_id) == (event,)
        assert runtime.snapshot_store.load(state.run_id).last_event_seq == created.last_event_seq
        await subscription.aclose()

    asyncio.run(scenario())


def test_parallel_children_isolate_context_and_return_partial_success():
    async def scenario():
        registry = CapabilityRegistry()
        read = ToolSpec(name="lookup", description="read", side_effect="read", handler=lambda *_: "value")
        write = ToolSpec(name="save", description="write", side_effect="write", handler=lambda *_: None)
        registry.register(read)
        registry.register(write)
        entered = asyncio.Event()
        release = asyncio.Event()

        class Model:
            async def respond(self, *, messages, context, purpose=None):
                from rentalmind.llm.protocol import ModelResponse

                assert purpose == "subagent"
                assert [tool["name"] for tool in context.tool_schemas] == ["lookup"]
                assert len(messages) == 2
                assert messages[0].content.startswith("Runtime budget reference: 2 tool call(s)")
                if messages[1].content == "fail":
                    await entered.wait()
                    release.set()
                    raise RuntimeError("unavailable")
                entered.set()
                await release.wait()
                return ModelResponse(Message.assistant("ok"))

        runner = ParallelSubAgentRunner(llm=Model(), registry=registry, allowed_tools={"lookup"})
        results = await asyncio.wait_for(runner.run(["pass", "fail"]), 2)
        assert [result.status for result in results] == ["completed", "failed"]
        assert results[0].answer == "ok"
        with pytest.raises(ValueError):
            ParallelSubAgentRunner(llm=Model(), registry=registry, allowed_tools={"save"})

    asyncio.run(scenario())
