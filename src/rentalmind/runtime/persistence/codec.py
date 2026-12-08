"""Canonical serialization for RunState and SessionSnapshot."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

from ...planning.models import Plan
from ...context.compaction_models import RunContextCompactionState
from ..state import RunLimits, RunState, RunStatus
from ...understanding.complexity import ComplexityClass
from ...understanding.models import IntentSet
from .models import SessionSnapshot


def state_to_dict(state: RunState) -> dict[str, Any]:
    return {
        "run_id": state.run_id,
        "session_id": state.session_id,
        "original_user_message": state.original_user_message,
        "user_id": state.user_id,
        "status": state.status.value,
        "messages": [message.to_dict() for message in state.messages],
        "complexity_class": (
            state.complexity_class.value if state.complexity_class is not None else None
        ),
        "complexity_reasons": list(state.complexity_reasons),
        "intent_set": state.intent_set.to_dict() if state.intent_set else None,
        "plan": state.plan.to_dict() if state.plan else None,
        "current_step_id": state.current_step_id,
        "task_id": state.task_id,
        "iteration_count": state.iteration_count,
        "tool_call_count": state.tool_call_count,
        "failed_tool_call_count": state.failed_tool_call_count,
        "tool_retry_counts": [list(item) for item in state.tool_retry_counts],
        "active_tool_call_ids": list(state.active_tool_call_ids),
        "limits": {
            "max_iterations": state.limits.max_iterations,
            "max_tool_calls": state.limits.max_tool_calls,
            "max_failed_tool_calls": state.limits.max_failed_tool_calls,
            "max_retries_per_tool": state.limits.max_retries_per_tool,
            "run_timeout_seconds": state.limits.run_timeout_seconds,
            "default_tool_timeout_seconds": state.limits.default_tool_timeout_seconds,
        },
        "last_error": state.last_error,
        "waiting_reason": state.waiting_reason,
        "final_message": state.final_message,
        "last_event_seq": state.last_event_seq,
        "event_count": state.event_count,
        "context_compaction": (
            state.context_compaction.to_dict()
            if state.context_compaction is not None
            else None
        ),
        "metadata": state.metadata,
    }


def state_from_dict(value: Mapping[str, Any]) -> RunState:
    from ..messages import Message

    raw_complexity = value.get("complexity_class")
    raw_intent = value.get("intent_set")
    raw_plan = value.get("plan")
    raw_limits = value.get("limits") or {}
    raw_retry_counts = value.get("tool_retry_counts") or ()
    return RunState(
        run_id=str(value.get("run_id", "")),
        session_id=str(value.get("session_id", "")),
        original_user_message=str(value.get("original_user_message", "")),
        user_id=str(value.get("user_id", "anonymous")),
        status=RunStatus(str(value.get("status", RunStatus.CREATED.value))),
        messages=tuple(Message.from_dict(item) for item in value.get("messages", ())),
        complexity_class=(
            ComplexityClass(str(raw_complexity)) if raw_complexity is not None else None
        ),
        complexity_reasons=tuple(str(item) for item in value.get("complexity_reasons", ())),
        intent_set=IntentSet.from_dict(raw_intent) if isinstance(raw_intent, Mapping) else None,
        plan=Plan.from_dict(raw_plan) if isinstance(raw_plan, Mapping) else None,
        current_step_id=value.get("current_step_id"),
        task_id=value.get("task_id"),
        iteration_count=int(value.get("iteration_count", 0)),
        tool_call_count=int(value.get("tool_call_count", 0)),
        failed_tool_call_count=int(value.get("failed_tool_call_count", 0)),
        tool_retry_counts=tuple(
            (str(item[0]), int(item[1]))
            for item in raw_retry_counts
            if isinstance(item, (list, tuple)) and len(item) == 2
        ),
        active_tool_call_ids=tuple(str(item) for item in value.get("active_tool_call_ids", ())),
        limits=RunLimits(
            max_iterations=int(raw_limits.get("max_iterations", 8)),
            max_tool_calls=int(raw_limits.get("max_tool_calls", 8)),
            max_failed_tool_calls=int(raw_limits.get("max_failed_tool_calls", 3)),
            max_retries_per_tool=int(raw_limits.get("max_retries_per_tool", 1)),
            run_timeout_seconds=float(raw_limits.get("run_timeout_seconds", 30.0)),
            default_tool_timeout_seconds=float(
                raw_limits.get("default_tool_timeout_seconds", 2.0)
            ),
        ),
        last_error=value.get("last_error"),
        waiting_reason=value.get("waiting_reason"),
        final_message=value.get("final_message"),
        last_event_seq=int(value.get("last_event_seq", 0)),
        event_count=int(value.get("event_count", 0)),
        context_compaction=(
            RunContextCompactionState.from_dict(value.get("context_compaction"))
            if value.get("context_compaction") is not None
            else None
        ),
        metadata=dict(value.get("metadata") or {}),
    )


def canonical_state_hash(state: RunState) -> str:
    encoded = json.dumps(
        state_to_dict(state),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def snapshot_for_state(state: RunState) -> SessionSnapshot:
    return SessionSnapshot.now(
        run_id=state.run_id,
        session_id=state.session_id,
        user_id=state.user_id,
        state=state_to_dict(state),
        last_event_seq=state.last_event_seq,
        state_hash=canonical_state_hash(state),
    )
