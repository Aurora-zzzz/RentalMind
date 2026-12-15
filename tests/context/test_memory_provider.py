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


def test_only_uncovered_recent_turns_are_referenced_and_bounded():
    import json
    from types import SimpleNamespace
    from rentalmind.context.providers.memory import MemoryContextProvider
    from rentalmind.memory.models import MemoryQueryPlan, MemoryReadResult, SessionSummary, WorkingTurn

    provider = MemoryContextProvider()
    turns = (WorkingTurn("user", "covered", source_event_id="old"),
             *[WorkingTurn("assistant", "A" * 500, source_event_id=str(i)) for i in range(12)],
             WorkingTurn("user", "latest", source_event_id="new"))
    no_summary = SimpleNamespace(memory_result=MemoryReadResult(MemoryQueryPlan("u", "s"), working=turns))
    assert provider.supports(no_summary)
    context = SimpleNamespace(memory_result=MemoryReadResult(
        MemoryQueryPlan("u", "s"), working=turns,
        summary=SessionSummary("s", "summary " * 500, source_event_ids=("old",)),
    ))
    block = provider.collect(context)
    text = block.content["messages"][0].content
    row = json.loads(text.split("\n", 1)[1])
    assert block.estimated_tokens == len(text) // 3 <= 1200
    assert row["summary"] and row["omitted"]
    recent = provider.collect(no_summary)
    data = json.loads(recent.content["messages"][0].content.split("\n", 1)[1])
    assert data["recent_turns"][-1]["content"] == "latest"
    assert all(len(turn["content"]) <= 300 for turn in data["recent_turns"])

    covered = SimpleNamespace(memory_result=MemoryReadResult(
        MemoryQueryPlan("u", "s"), working=(turns[0], turns[-1]),
        summary=SessionSummary("s", "short", source_event_ids=("old",)),
    ))
    data = json.loads(provider.collect(covered).content["messages"][0].content.split("\n", 1)[1])
    assert data["recent_turns"] == [{"role": "user", "content": "latest"}]


def test_workspace_crops_optional_fields_before_core_and_keeps_snapshot_intact():
    import json
    from rentalmind.capabilities.rental_context import RentalCaseContextProvider

    provider = RentalCaseContextProvider(None)
    source = {"active": {"constraints": {"max_rent": 2000}, "selected_listing_id": "chosen",
                         "last_search_refs": {"#1": "chosen"}, "external_listings": {"a": "X" * 4000}},
              "other_cases": [{"title": "Y" * 4000}],}
    provider.snapshot.set(source)
    block = provider.collect(None)
    text = block.content["messages"][0].content
    data = json.loads(text.split("\n", 1)[1])
    assert block.estimated_tokens == len(text) // 3 <= 1200
    assert data["active"]["constraints"] == {"max_rent": 2000}
    assert data["active"]["selected_listing_id"] == "chosen"
    assert data["active"]["last_search_refs"] == {"#1": "chosen"}
    assert not data["other_cases"] and not data["active"]["external_listings"]
    assert source["other_cases"] and source["active"]["external_listings"]
