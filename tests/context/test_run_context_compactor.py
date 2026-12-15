import asyncio

from rentalmind.context.compaction_models import ContextBudget, RunContextCompactionState
from rentalmind.context.compactor import RunContextCompactor
from rentalmind.context.models import ContextSnapshot
from rentalmind.runtime.messages import Message, ToolCall
from rentalmind.runtime.state import RunState


def _context(messages):
    return ContextSnapshot(
        messages=tuple(messages),
        tool_schemas=(),
        blocks=(),
        provider_names=("transcript",),
        estimated_tokens=max(1, sum(len(str(item.to_dict())) for item in messages) // 4),
    )


def _compactor(**overrides):
    values = {
        "context_window_tokens": 300,
        "response_reserve_tokens": 20,
        "safety_margin_tokens": 10,
        "soft_trigger_ratio": 0.5,
        "hard_trigger_ratio": 0.8,
        "min_recent_messages": 2,
        "max_recent_messages": 2,
        "max_compactions_per_run": 2,
    }
    values.update(overrides)
    return RunContextCompactor(budget=ContextBudget(**values))


def test_compactor_keeps_canonical_messages_and_adds_rolling_summary():
    messages = tuple(Message.user(f"message-{index} " + "x" * 80) for index in range(6))
    state = RunState(
        run_id="run-1",
        session_id="session-1",
        original_user_message="message-0",
        messages=messages,
        last_event_seq=12,
    )
    compactor = _compactor()
    before = RunContextCompactionState()

    projection, after = asyncio.run(
        compactor.compact(
            state=state,
            context=_context(messages),
            compaction_state=before,
        )
    )

    assert state.messages == messages
    assert projection.compacted is True
    assert projection.messages[0].role == "user"
    assert projection.messages[-2:] == messages[-2:]
    assert after.summary_version == 1
    assert after.covered_event_seq == 12


def test_compactor_moves_tool_call_with_result_into_recent_tail():
    call = ToolCall(id="call-1", name="search", arguments={"q": "metro"})
    messages = (
        Message.user("find a home"),
        Message.assistant("", tool_calls=(call,)),
        Message.tool_result(tool_call_id="call-1", name="search", content="result"),
        Message.assistant("I found one"),
    )
    state = RunState(
        run_id="run-1",
        session_id="session-1",
        original_user_message="find a home",
        messages=messages,
    )
    compactor = _compactor(max_recent_messages=2)

    projection, _ = asyncio.run(
        compactor.compact(
            state=state,
            context=_context(messages),
            compaction_state=RunContextCompactionState(),
        )
    )

    tail = projection.messages
    assert any(
        message.role == "assistant"
        and any(item.id == "call-1" for item in message.tool_calls)
        for message in tail
    )
    assert any(message.role == "tool" and message.tool_call_id == "call-1" for message in tail)


def test_compactor_falls_back_when_summary_client_fails():
    class FailingSummary:
        async def summarize(self, **kwargs):
            raise RuntimeError("provider unavailable")

    messages = tuple(Message.user("x" * 90) for _ in range(6))
    state = RunState(
        run_id="run-1",
        session_id="session-1",
        original_user_message="x",
        messages=messages,
    )
    compactor = RunContextCompactor(
        budget=ContextBudget(
            context_window_tokens=300,
            response_reserve_tokens=20,
            safety_margin_tokens=10,
            soft_trigger_ratio=0.5,
            hard_trigger_ratio=0.8,
            min_recent_messages=2,
            max_recent_messages=2,
        ),
        summary_client=FailingSummary(),
    )

    projection, after = asyncio.run(
        compactor.compact(
            state=state,
            context=_context(messages),
            compaction_state=RunContextCompactionState(),
        )
    )

    assert projection.fallback_used is True
    assert projection.dropped_message_count == 4
    assert after.compaction_count == 0


def test_compactor_summarizes_one_oversized_message_instead_of_resending_it():
    message = Message.user("budget 3500 and whole-rent preference " + ("details " * 180))
    state = RunState(
        run_id="run-large-user",
        session_id="session-1",
        original_user_message=message.content,
        messages=(message,),
        last_event_seq=4,
    )
    compactor = _compactor(
        context_window_tokens=300,
        hard_trigger_ratio=0.7,
        max_recent_messages=2,
    )

    projection, after = asyncio.run(
        compactor.compact(
            state=state,
            context=_context((message,)),
            compaction_state=RunContextCompactionState(),
        )
    )

    assert projection.compacted is True
    assert projection.dropped_message_count == 1
    assert projection.rolling_summary
    assert projection.messages[0].role == "user"
    assert after.covered_event_seq == 4
    assert state.messages == (message,)


def test_should_not_summarize_when_only_provider_overhead_exceeds_soft_limit():
    message = Message.user("预算 3000 元，优先近地铁")
    state = RunState(
        run_id="run-overhead-only",
        session_id="session-1",
        original_user_message=message.content,
        messages=(message,),
    )
    compactor = _compactor(context_window_tokens=300, soft_trigger_ratio=0.2)
    context = ContextSnapshot(
        messages=(message,),
        tool_schemas=(),
        blocks=(),
        provider_names=("transcript", "capabilities"),
        estimated_tokens=250,
    )

    assert compactor.should_compact(
        state=state,
        context=context,
        compaction_state=RunContextCompactionState(),
    ) is False



def test_tier_one_persists_without_summary_and_hard_limit_narrows():
    call = ToolCall("old", "lookup", {})
    messages = (Message.user("start"), Message.assistant("", tool_calls=(call,)),
                Message.tool_result(tool_call_id=call.id, name=call.name, content="x" * 2400),
                Message.user("recent"))
    state = RunState("run", "session", "start", messages=messages)
    compactor = _compactor(context_window_tokens=1200, min_recent_messages=1, max_recent_messages=1)
    result, updated = asyncio.run(compactor.compact(
        state=state, context=_context(messages), compaction_state=RunContextCompactionState()))
    assert updated.cleared_tool_before == 3 and updated.compaction_count == 0
    assert "cleared old lookup" in result.messages[2].content
    assert compactor.project(state, updated) == result.messages
    assert state.messages == messages

    tight = _compactor(context_window_tokens=800, min_recent_messages=1, max_recent_messages=3)
    narrowed, current = tight.narrow(state=state, context=_context(result.messages), compaction_state=updated)
    assert narrowed.messages == compactor.project(state, updated)
    assert current == updated
    narrowed, current = tight.narrow(state=state, context=_context(messages),
                                     compaction_state=RunContextCompactionState())
    assert narrowed.messages == (messages[-1],)
    assert current.retained_message_start == 3
