from __future__ import annotations

import pytest

from rentalmind.memory.models import ProfileItem
from rentalmind.memory.models import (
    EpisodicEvent,
    EpisodicScope,
    MemoryCandidate,
    MemoryCandidateKind,
    MemoryQuery,
    MemoryQueryPlan,
    MemoryReadResult,
    MemoryStatus,
    MemoryWriteRequest,
    ProfileDocument,
    SessionSummary,
    WorkingTurn,
)
from rentalmind.runtime.state import RunState


def test_four_layer_models_are_structured_and_serializable() -> None:
    turn = WorkingTurn(role="user", content="长期偏好地铁附近")
    summary = SessionSummary(
        session_id="session-1",
        summary="用户偏好地铁附近",
        covered_event_seq=4,
    )
    profile = ProfileDocument(
        user_id="user-1",
        items=(ProfileItem("pref", "commute_target", "地铁附近", "preference"),),
    )
    event = EpisodicEvent(
        event_id="memory-event-1",
        user_id="user-1",
        session_id="session-1",
        event_type="listing_decision",
        payload={"action": "rejected"},
        listing_id="listing-1",
    )
    plan = MemoryQueryPlan(
        user_id="user-1",
        session_id="session-1",
        episodic_scope=EpisodicScope.USER,
        filters={"listing_id": "listing-1"},
        reason="explicit_history_question",
    )
    result = MemoryReadResult(
        plan=plan,
        working=(turn,),
        summary=summary,
        profile=profile,
        episodic=(event,),
        layer_status={layer: MemoryStatus.OK for layer in ("working", "summary", "profile", "episodic")},
    )

    assert result.to_dict()["episodic_count"] == 1
    assert result.to_dict()["plan"]["episodic_scope"] == "user"
    assert ProfileDocument.from_dict(profile.to_dict()) == profile
    assert event.to_dict()["listing_id"] == "listing-1"


def test_memory_query_plan_preserves_scope_and_limits() -> None:
    plan = MemoryQueryPlan(
        user_id="user-1",
        session_id="session-1",
        episodic_scope=EpisodicScope.NONE,
        max_working_items=8,
        max_episodic_items=2,
        reason="ordinary_request",
    )

    assert plan.episodic_scope is EpisodicScope.NONE
    assert plan.max_working_items == 8
    assert plan.max_episodic_items == 2


def test_memory_read_and_write_results_are_immutable_views() -> None:
    plan = MemoryQueryPlan(user_id="user-1", session_id="session-1")
    result = MemoryReadResult(
        plan=plan,
        layer_status={"working": MemoryStatus.OK},
        errors={"episodic": "not requested"},
    )
    request = MemoryWriteRequest(
        user_id="user-1",
        session_id="session-1",
        turns=(WorkingTurn(role="user", content="hello"),),
    )

    with pytest.raises(TypeError):
        result.layer_status["summary"] = MemoryStatus.SKIPPED  # type: ignore[index]
    assert request.turns[0].content == "hello"


def test_invalid_memory_identity_and_candidate_confidence_are_rejected() -> None:
    with pytest.raises(ValueError, match="user_id"):
        MemoryQuery(user_id="", session_id="session-1")

    with pytest.raises(ValueError, match="confidence"):
        MemoryCandidate(
            kind=MemoryCandidateKind.PROFILE,
            payload={"preference": "top floor"},
            confidence=1.1,
        )


def test_write_request_defaults_to_no_durable_extraction() -> None:
    request = MemoryWriteRequest(user_id="user-1", session_id="session-1")

    assert request.allow_durable_extraction is False


def test_run_state_carries_user_scope_without_copying_memory_contents() -> None:
    state = RunState.create(
        user_message="find a two-bedroom apartment",
        session_id="session-1",
        user_id="user-1",
    )

    assert state.user_id == "user-1"
    assert state.messages == ()
