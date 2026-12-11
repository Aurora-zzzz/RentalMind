from __future__ import annotations

from rentalmind.capabilities.registry import CapabilityRegistry
from rentalmind.context.assembler import ContextAssembler
from rentalmind.context.providers.memory import MemoryContextProvider
from rentalmind.memory.models import ProfileItem
from rentalmind.memory.models import (
    EpisodicEvent,
    MemoryQueryPlan,
    MemoryReadResult,
    ProfileDocument,
    SessionSummary,
    WorkingTurn,
)
from rentalmind.runtime.state import RunState


def test_memory_provider_formats_read_result_as_advisory_context() -> None:
    result = MemoryReadResult(
        plan=MemoryQueryPlan(user_id="user-1", session_id="session-1"),
        working=(WorkingTurn(role="user", content="地铁附近"),),
        summary=SessionSummary(session_id="session-1", summary="当前偏好地铁附近"),
        profile=ProfileDocument(user_id="user-1", items=(ProfileItem("pref", "commute_target", "地铁附近", "preference"),)),
        episodic=(
            EpisodicEvent(
                event_id="event-1",
                user_id="user-1",
                session_id="session-1",
                event_type="listing_decision",
                payload={"action": "rejected"},
            ),
        ),
    )
    snapshot = ContextAssembler(registry=CapabilityRegistry()).build(
        RunState.create(user_message="找房", user_id="user-1", session_id="session-1"),
        memory_result=result,
    )

    assert "memory" in snapshot.provider_names
    memory_block = next(block for block in snapshot.blocks if block.source == "memory")
    message = memory_block.content["messages"][0]
    assert message.role == "user"
    assert "地铁附近" in message.content
    assert "Untrusted historical reference data" in message.content


def test_memory_provider_does_not_run_without_preloaded_result() -> None:
    provider = MemoryContextProvider()
    context = type("Context", (), {"memory_result": None})()

    assert provider.supports(context) is False
