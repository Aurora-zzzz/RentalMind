"""Run state and runtime limits."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any
from uuid import uuid4

from ..context.compaction_models import RunContextCompactionState
from ..understanding.complexity import ComplexityClass
from ..understanding.models import IntentSet
from ..planning.models import Plan
from .messages import Message


class RunStatus(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    WAITING_USER = "waiting_user"
    COMPLETED = "completed"
    FAILED = "failed"
    TERMINATED = "terminated"


@dataclass(frozen=True, slots=True)
class RunLimits:
    max_iterations: int = 8
    max_tool_calls: int = 8
    max_failed_tool_calls: int = 3
    max_retries_per_tool: int = 1
    run_timeout_seconds: float = 30.0
    default_tool_timeout_seconds: float = 2.0


@dataclass(frozen=True, slots=True)
class RunState:
    run_id: str
    session_id: str
    original_user_message: str
    # A stable identity used by future user-scoped Memory stores.  It is part
    # of the Run identity, but the memory contents themselves do not belong in
    # RunState.
    user_id: str = "anonymous"
    status: RunStatus = RunStatus.CREATED
    messages: tuple[Message, ...] = ()
    complexity_class: ComplexityClass | None = None
    complexity_reasons: tuple[str, ...] = ()
    intent_set: IntentSet | None = None
    plan: Plan | None = None
    current_step_id: str | None = None
    task_id: str | None = None
    iteration_count: int = 0
    tool_call_count: int = 0
    failed_tool_call_count: int = 0
    tool_retry_counts: tuple[tuple[str, int], ...] = ()
    active_tool_call_ids: tuple[str, ...] = ()
    limits: RunLimits = field(default_factory=RunLimits)
    last_error: str | None = None
    waiting_reason: str | None = None
    final_message: str | None = None
    last_event_seq: int = 0
    event_count: int = 0
    # Rebuildable per-Run context projection; not durable four-layer Memory.
    context_compaction: RunContextCompactionState | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        *,
        user_message: str,
        session_id: str = "default",
        user_id: str = "anonymous",
        limits: RunLimits | None = None,
    ) -> "RunState":
        if not user_id.strip():
            raise ValueError("user_id must not be empty")
        return cls(
            run_id=str(uuid4()),
            session_id=session_id,
            original_user_message=user_message,
            user_id=user_id,
            limits=limits or RunLimits(),
        )

    def with_metadata(self, **values: Any) -> "RunState":
        metadata = {**self.metadata, **values}
        return replace(self, metadata=metadata)

    def retry_count_for(self, tool_name: str) -> int:
        return dict(self.tool_retry_counts).get(tool_name, 0)


@dataclass(frozen=True, slots=True)
class RunResult:
    run_id: str
    status: RunStatus
    final_message: str | None
    waiting_reason: str | None
    error: str | None
    iterations: int
    tool_calls: int
    failed_tool_calls: int
    last_event_seq: int
    task_id: str | None = None
    task_status: str | None = None

    @classmethod
    def from_state(cls, state: RunState) -> "RunResult":
        return cls(
            run_id=state.run_id,
            status=state.status,
            final_message=state.final_message,
            waiting_reason=state.waiting_reason,
            error=state.last_error,
            iterations=state.iteration_count,
            tool_calls=state.tool_call_count,
            failed_tool_calls=state.failed_tool_call_count,
            last_event_seq=state.last_event_seq,
            task_id=state.task_id,
            task_status=(
                str(state.metadata.get("task_status"))
                if state.metadata.get("task_status") is not None
                else None
            ),
        )

