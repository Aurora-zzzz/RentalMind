from __future__ import annotations

import asyncio
from dataclasses import replace

from rentalmind.context.compaction_models import RunContextCompactionState
from rentalmind.evaluation.context_strategies import (
    RecentMessageTruncateCompactor,
    StructuredFactsPlusRecentCompactor,
    build_context_budget,
)
from rentalmind.runtime.messages import Message
from rentalmind.runtime.state import RunState
from rentalmind.tools.registry import ToolRegistry
from rentalmind.context.assembler import ContextAssembler


def _long_state() -> RunState:
    message = (
        "历史噪声；" * 2200
    ) + "最终约束：预算 3500 元，整租，采光优先。请给我推荐房源。"
    state = RunState.create(
        user_message=message,
        session_id="context-test",
        user_id="context-user",
    )
    return replace(state, messages=(Message.user(message),))


def test_recent_projection_is_bounded_without_summary_call() -> None:
    state = _long_state()
    compactor = RecentMessageTruncateCompactor(budget=build_context_budget())
    context = ContextAssembler(registry=ToolRegistry()).build(state, apply_budget=False)

    assert compactor.should_compact(
        state=state,
        context=context,
        compaction_state=RunContextCompactionState(),
    )
    projection, next_state = asyncio.run(
        compactor.compact(
            state=state,
            context=context,
            compaction_state=RunContextCompactionState(),
        )
    )
    assert projection.compacted
    assert projection.metadata["source"] == "recent_message_truncate"
    assert next_state.compaction_count == 1


def test_structured_projection_keeps_budget_and_rent_type() -> None:
    state = _long_state()
    compactor = StructuredFactsPlusRecentCompactor(budget=build_context_budget())
    context = ContextAssembler(registry=ToolRegistry()).build(state, apply_budget=False)

    projection, _ = asyncio.run(
        compactor.compact(
            state=state,
            context=context,
            compaction_state=RunContextCompactionState(),
        )
    )
    serialized = "\n".join(str(message.content) for message in projection.messages)
    assert "monthly_rent_limit=3500" in serialized
    assert "rent_type=整租" in serialized
    assert "lighting_preference=采光" in serialized
