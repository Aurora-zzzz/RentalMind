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
    assert any(message.role == "user" and "Historical run summary" in message.content
               for message in llm.calls[1].messages)
    events = runtime.event_log.for_run(result.run_id)
    event_types = [event.type for event in events]
    assert EventType.CONTEXT_COMPACTION_STARTED in event_types
    assert EventType.CONTEXT_COMPACTION_COMPLETED in event_types
    assert EventType.CONTEXT_BUDGET_EXCEEDED not in event_types



def test_three_consecutive_compressed_turns_reuse_and_then_summarize_only_increment():
    from rentalmind.context.summarizer import ContextSummaryResult
    from rentalmind.llm.serialization import serialize_anthropic_request

    class Summary:
        def __init__(self):
            self.inputs = []

        async def summarize(self, **kwargs):
            self.inputs.append(kwargs)
            return ContextSummaryResult(f"digest-{len(self.inputs)}", kwargs["covered_event_seq"])

    async def run():
        summary = Summary()
        registry = CapabilityRegistry()
        registry.register(ToolSpec(name="lookup", description="short schema", input_schema={"type": "object"},
                                   handler=lambda args, ctx: {"value": "x" * args["size"]}))

        def respond(messages, context, index):
            payload = serialize_anthropic_request(messages=messages, context=context, model="mock", max_tokens=128)
            assert payload["system"] == "static"
            if index in (1, 2, 3):
                assert "first-user" not in str(payload["messages"])
                assert f"digest-{1 if index < 3 else 2}" in str(payload["messages"])
                blocks = [block for row in payload["messages"]
                          for block in (row["content"] if isinstance(row["content"], list) else [])]
                for i, block in enumerate(blocks):
                    if block["type"] == "tool_result":
                        assert any(old["type"] == "tool_use" and old["id"] == block["tool_use_id"]
                                   for old in blocks[:i])
            if index < 3:
                return Message.assistant(("observation-" + str(index)) * (200 if index == 2 else 1),
                    tool_calls=(ToolCall(f"call-{index}", "lookup", {"size": 60}),))
            return Message.assistant("done")

        runtime = Runtime(
            llm=ScriptedFakeLLM(responder=respond), registry=registry, system_prompt="static",
            context_compactor=RunContextCompactor(
                summary_client=summary, budget=ContextBudget(
                    context_window_tokens=1800, response_reserve_tokens=100, safety_margin_tokens=50,
                    soft_trigger_ratio=.5, hard_trigger_ratio=.95, min_recent_messages=2, max_recent_messages=2,
                )),
        )
        result = await runtime.run(user_message="first-user " + "a" * 3200)
        assert result.status == RunStatus.COMPLETED
        assert len(summary.inputs) == 2
        assert [m.role for m in summary.inputs[0]["messages"]] == ["user"]
        assert [m.role for m in summary.inputs[1]["messages"]] == ["assistant", "tool", "assistant", "tool"]
        assert summary.inputs[1]["previous_summary"] == "digest-1"
        canonical = runtime.recovery.restore(result.run_id).messages
        assert canonical[0].content.startswith("first-user")

    asyncio.run(run())


def test_plan_and_failed_summary_do_not_change_serialized_system_prefix():
    from rentalmind.llm.serialization import serialize_anthropic_request
    from rentalmind.runtime.state import RunState

    class Unavailable:
        async def summarize(self, **kwargs):
            raise TimeoutError()

    async def run():
        runtime = Runtime(llm=ScriptedFakeLLM(), registry=CapabilityRegistry(), system_prompt="static",
                          context_compactor=RunContextCompactor(summary_client=Unavailable(),
                              budget=ContextBudget(context_window_tokens=1000, response_reserve_tokens=100,
                                  safety_margin_tokens=50, min_recent_messages=2, max_recent_messages=2)))
        before = RunState("run", "session", "first", messages=(Message.user("recent"),))
        first = runtime.context_assembler.build(before)
        message = Message.user("recent")
        state = RunState("run", "session", "first", messages=(
            Message.user("first" * 800), Message.assistant("old"), Message.user("next"), message),
            plan=({"id": "p", "title": "inspect"},),
        )
        # Exercise the projection independently of event replay for this synthetic state.
        from rentalmind.context.compaction_models import RunContextCompactionState
        projection, updated = await runtime.context_compactor.compact(
            state=state, context=runtime.context_assembler.build(state),
            compaction_state=RunContextCompactionState(rolling_summary="previous digest"),
        )
        assert projection.fallback_used and updated.failed_summary_count == 1
        assert "previous digest" in str(projection.messages)
        after = runtime.context_assembler.build(state, transcript_messages=projection.messages)
        def payload(context):
            return serialize_anthropic_request(messages=context.messages, context=context, model="mock", max_tokens=64)
        assert payload(first)["system"] == payload(after)["system"] == "static"
        assert "inspect" in str(payload(after)["messages"])

    asyncio.run(run())
