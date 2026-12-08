"""Append-only event envelope and in-memory event log."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


class EventType:
    RUN_CREATED = "RunCreated"
    RUN_STARTED = "RunStarted"
    RUN_RESUMED = "RunResumed"
    USER_MESSAGE_APPENDED = "UserMessageAppended"
    REQUEST_COMPLEXITY_CLASSIFIED = "RequestComplexityClassified"
    REQUEST_UNDERSTANDING_STARTED = "RequestUnderstandingStarted"
    REQUEST_UNDERSTANDING_SKIPPED = "RequestUnderstandingSkipped"
    REQUEST_UNDERSTANDING_COMPLETED = "RequestUnderstandingCompleted"
    REQUEST_UNDERSTANDING_FAILED = "RequestUnderstandingFailed"
    PLAN_COMPILATION_STARTED = "PlanCompilationStarted"
    PLAN_COMPILATION_SKIPPED = "PlanCompilationSkipped"
    PLAN_COMPILATION_FAILED = "PlanCompilationFailed"
    PLAN_CREATED = "PlanCreated"
    PLAN_UPDATED = "PlanUpdated"
    AGENTIC_TASK_STARTED = "AgenticTaskStarted"
    AGENTIC_TASK_ATTACHED = "AgenticTaskAttached"
    TASK_OBSERVATION_RECORDED = "TaskObservationRecorded"
    TASK_ADAPTATION_APPLIED = "TaskAdaptationApplied"
    TASK_FEEDBACK_RECORDED = "TaskFeedbackRecorded"
    AGENTIC_TASK_WAITING_USER = "AgenticTaskWaitingUser"
    AGENTIC_TASK_COMPLETED = "AgenticTaskCompleted"
    AGENTIC_TASK_FAILED = "AgenticTaskFailed"
    MODEL_TURN_STARTED = "ModelTurnStarted"
    CONTEXT_SNAPSHOT_CREATED = "ContextSnapshotCreated"
    CONTEXT_COMPACTION_STARTED = "ContextCompactionStarted"
    CONTEXT_COMPACTION_COMPLETED = "ContextCompactionCompleted"
    CONTEXT_COMPACTION_FAILED = "ContextCompactionFailed"
    CONTEXT_BUDGET_EXCEEDED = "ContextBudgetExceeded"
    MEMORY_READ_COMPLETED = "MemoryReadCompleted"
    MEMORY_READ_FAILED = "MemoryReadFailed"
    MEMORY_WRITE_COMPLETED = "MemoryWriteCompleted"
    MEMORY_WRITE_FAILED = "MemoryWriteFailed"
    MEMORY_SUMMARY_UPDATED = "MemorySummaryUpdated"
    MEMORY_PROFILE_UPDATED = "MemoryProfileUpdated"
    MEMORY_EPISODIC_RECORDED = "MemoryEpisodicRecorded"
    CAPABILITY_CANDIDATES_RESOLVED = "CapabilityCandidatesResolved"
    CAPABILITY_SELECTION_RECORDED = "CapabilitySelectionRecorded"
    MODEL_CALL_COMPLETED = "ModelCallCompleted"
    MODEL_PROTOCOL_ERROR = "ModelProtocolError"
    ASSISTANT_RESPONSE_RECORDED = "AssistantResponseRecorded"
    RUNTIME_DECISION_RECORDED = "RuntimeDecisionRecorded"
    TOOL_CALL_REQUESTED = "ToolCallRequested"
    TOOL_CALL_STARTED = "ToolCallStarted"
    TOOL_CALL_COMPLETED = "ToolCallCompleted"
    TOOL_CALL_FAILED = "ToolCallFailed"
    TOOL_CALL_REJECTED = "ToolCallRejected"
    TOOL_RESULT_RECORDED = "ToolResultRecorded"
    RETRY_SCHEDULED = "RetryScheduled"
    BUDGET_EXCEEDED = "BudgetExceeded"
    RUN_WAITING_FOR_USER = "RunWaitingForUser"
    RUN_COMPLETED = "RunCompleted"
    RUN_FAILED = "RunFailed"
    RUN_TERMINATED = "RunTerminated"


@dataclass(frozen=True, slots=True)
class Event:
    event_id: str
    run_id: str
    session_id: str
    seq: int
    type: str
    payload: dict[str, Any]
    schema_version: int = 1
    occurred_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    causation_id: str | None = None
    correlation_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "run_id": self.run_id,
            "session_id": self.session_id,
            "seq": self.seq,
            "type": self.type,
            "payload": self.payload,
            "schema_version": self.schema_version,
            "occurred_at": self.occurred_at.isoformat(),
            "causation_id": self.causation_id,
            "correlation_id": self.correlation_id,
        }


class EventLog:
    """In-memory append-only event log used by phase 1.

    ``max_runs`` is optional so the deterministic kernel keeps its original
    behaviour by default, while a long-lived HTTP process can bound retained
    run history and avoid unbounded process-memory growth.
    """

    def __init__(self, *, max_runs: int | None = None) -> None:
        if max_runs is not None and max_runs <= 0:
            raise ValueError("max_runs must be positive when provided")
        self._events: dict[str, list[Event]] = {}
        self._run_order: list[str] = []
        self._max_runs = max_runs

    def append(
        self,
        *,
        run_id: str,
        session_id: str,
        event_type: str,
        payload: dict[str, Any],
        seq: int,
        causation_id: str | None = None,
        correlation_id: str | None = None,
    ) -> Event:
        events = self._events.setdefault(run_id, [])
        if not events:
            self._run_order.append(run_id)
            self._trim_if_needed()
        expected_seq = len(events) + 1
        if seq != expected_seq:
            raise ValueError(
                f"event sequence mismatch for {run_id}: expected {expected_seq}, got {seq}"
            )
        event = Event(
            event_id=str(uuid4()),
            run_id=run_id,
            session_id=session_id,
            seq=seq,
            type=event_type,
            payload=payload,
            causation_id=causation_id,
            correlation_id=correlation_id,
        )
        events.append(event)
        return event

    def for_run(self, run_id: str) -> tuple[Event, ...]:
        return tuple(self._events.get(run_id, ()))

    def run_ids(self) -> tuple[str, ...]:
        """Return retained Run IDs for local recovery and diagnostics."""

        return tuple(self._run_order)

    def _trim_if_needed(self) -> None:
        if self._max_runs is None:
            return
        while len(self._run_order) > self._max_runs:
            oldest = self._run_order.pop(0)
            self._events.pop(oldest, None)

