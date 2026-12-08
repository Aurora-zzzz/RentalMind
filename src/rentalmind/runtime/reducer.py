"""Pure event-to-state reducer."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from ..context.compaction_models import RunContextCompactionState
from .events import Event, EventType
from .messages import Message, ToolCall
from .state import RunState, RunStatus
from ..understanding.complexity import ComplexityClass
from ..understanding.models import IntentSet
from ..planning.models import Plan


def _message_from_payload(payload: dict[str, Any]) -> Message:
    return Message.from_dict(payload["message"])


class StateReducer:
    """Apply already-validated events without side effects."""

    def apply(self, state: RunState, event: Event) -> RunState:
        if event.run_id != state.run_id:
            raise ValueError("event belongs to another run")
        if event.seq != state.last_event_seq + 1:
            raise ValueError(
                f"expected event seq {state.last_event_seq + 1}, got {event.seq}"
            )

        next_state = self._apply_event(state, event)
        return replace(
            next_state,
            last_event_seq=event.seq,
            event_count=state.event_count + 1,
        )

    def _apply_event(self, state: RunState, event: Event) -> RunState:
        payload = event.payload
        event_type = event.type

        if event_type == EventType.RUN_CREATED:
            return replace(state, status=RunStatus.CREATED)
        if event_type == EventType.RUN_STARTED:
            self._require_status(state, {RunStatus.CREATED})
            return replace(state, status=RunStatus.RUNNING)
        if event_type == EventType.RUN_RESUMED:
            self._require_status(state, {RunStatus.WAITING_USER})
            return replace(state, status=RunStatus.RUNNING, waiting_reason=None)
        if event_type == EventType.USER_MESSAGE_APPENDED:
            self._require_active(state)
            return replace(
                state,
                messages=state.messages + (_message_from_payload(payload),),
            )
        if event_type == EventType.REQUEST_COMPLEXITY_CLASSIFIED:
            self._require_status(state, {RunStatus.RUNNING})
            return replace(
                state,
                complexity_class=ComplexityClass(str(payload["primary_class"])),
                complexity_reasons=tuple(
                    str(reason) for reason in payload.get("reasons", ())
                ),
            )
        if event_type == EventType.REQUEST_UNDERSTANDING_COMPLETED:
            self._require_status(state, {RunStatus.RUNNING})
            return replace(
                state,
                intent_set=IntentSet.from_dict(payload["intent_set"]),
            )
        if event_type in {
            EventType.REQUEST_UNDERSTANDING_STARTED,
            EventType.REQUEST_UNDERSTANDING_SKIPPED,
            EventType.REQUEST_UNDERSTANDING_FAILED,
            EventType.PLAN_COMPILATION_STARTED,
            EventType.PLAN_COMPILATION_SKIPPED,
            EventType.PLAN_COMPILATION_FAILED,
        }:
            self._require_status(state, {RunStatus.RUNNING})
            return state
        if event_type == EventType.PLAN_CREATED:
            self._require_status(state, {RunStatus.RUNNING})
            plan = Plan.from_dict(payload["plan"])
            return replace(
                state,
                plan=plan,
                current_step_id=(
                    payload.get("current_step_id")
                    or (plan.current_step.step_id if plan.current_step else None)
                ),
            )
        if event_type == EventType.PLAN_UPDATED:
            self._require_status(state, {RunStatus.RUNNING})
            plan = Plan.from_dict(payload["plan"])
            return replace(
                state,
                plan=plan,
                current_step_id=(
                    payload.get("current_step_id")
                    or (plan.current_step.step_id if plan.current_step else None)
                ),
            )
        if event_type in {
            EventType.AGENTIC_TASK_STARTED,
            EventType.AGENTIC_TASK_ATTACHED,
        }:
            self._require_status(state, {RunStatus.RUNNING})
            task_id = str(payload.get("task_id", "")).strip()
            if not task_id:
                raise ValueError("agentic task event requires task_id")
            return replace(
                state,
                task_id=task_id,
                metadata={
                    **state.metadata,
                    "task_type": payload.get("task_type"),
                    "task_status": payload.get("task_status", "active"),
                },
            )
        if event_type in {
            EventType.TASK_OBSERVATION_RECORDED,
            EventType.TASK_ADAPTATION_APPLIED,
            EventType.TASK_FEEDBACK_RECORDED,
            EventType.AGENTIC_TASK_WAITING_USER,
            EventType.AGENTIC_TASK_COMPLETED,
            EventType.AGENTIC_TASK_FAILED,
        }:
            self._require_status(
                state,
                {
                    RunStatus.RUNNING,
                    RunStatus.WAITING_USER,
                    RunStatus.COMPLETED,
                    RunStatus.FAILED,
                    RunStatus.TERMINATED,
                },
            )
            task_status = payload.get("task_status")
            if task_status is None:
                return state
            return replace(
                state,
                metadata={**state.metadata, "task_status": task_status},
            )
        if event_type == EventType.MODEL_TURN_STARTED:
            self._require_status(state, {RunStatus.RUNNING})
            return replace(state, iteration_count=state.iteration_count + 1)
        if event_type in {
            EventType.CONTEXT_SNAPSHOT_CREATED,
            EventType.CONTEXT_COMPACTION_STARTED,
            EventType.CONTEXT_COMPACTION_FAILED,
        }:
            self._require_status(state, {RunStatus.RUNNING})
            return state
        if event_type == EventType.CONTEXT_COMPACTION_COMPLETED:
            self._require_status(state, {RunStatus.RUNNING})
            raw_state = payload.get("compaction_state")
            if not isinstance(raw_state, dict):
                return state
            return replace(
                state,
                context_compaction=RunContextCompactionState.from_dict(raw_state),
            )
        if event_type in {
            EventType.MEMORY_READ_COMPLETED,
            EventType.MEMORY_READ_FAILED,
        }:
            # Memory is a read-only context projection in phase 5B.  Its
            # contents do not become a second source of RunState facts.
            self._require_status(state, {RunStatus.RUNNING})
            return state
        if event_type in {
            EventType.MEMORY_WRITE_COMPLETED,
            EventType.MEMORY_WRITE_FAILED,
            EventType.MEMORY_SUMMARY_UPDATED,
            EventType.MEMORY_PROFILE_UPDATED,
            EventType.MEMORY_EPISODIC_RECORDED,
        }:
            # Memory writes happen after the business Run reaches a terminal
            # state.  They are audited, but never become another RunState
            # source of truth.
            self._require_status(
                state,
                {
                    RunStatus.WAITING_USER,
                    RunStatus.COMPLETED,
                    RunStatus.FAILED,
                    RunStatus.TERMINATED,
                },
            )
            return state
        if event_type in {
            EventType.CAPABILITY_CANDIDATES_RESOLVED,
            EventType.CAPABILITY_SELECTION_RECORDED,
        }:
            self._require_status(state, {RunStatus.RUNNING})
            return state
        if event_type == EventType.ASSISTANT_RESPONSE_RECORDED:
            self._require_status(state, {RunStatus.RUNNING})
            return replace(
                state,
                messages=state.messages + (_message_from_payload(payload),),
            )
        if event_type == EventType.RUNTIME_DECISION_RECORDED:
            self._require_status(state, {RunStatus.RUNNING})
            return replace(state, metadata={**state.metadata, "last_action": payload})
        if event_type == EventType.TOOL_CALL_REQUESTED:
            self._require_status(state, {RunStatus.RUNNING})
            call_id = str(payload["tool_call_id"])
            if call_id in state.active_tool_call_ids:
                raise ValueError(f"duplicate active tool call id: {call_id}")
            return replace(
                state,
                tool_call_count=state.tool_call_count + 1,
                active_tool_call_ids=state.active_tool_call_ids + (call_id,),
            )
        if event_type == EventType.TOOL_CALL_STARTED:
            self._require_active_tool_call(state, payload)
            return state
        if event_type in {
            EventType.TOOL_CALL_COMPLETED,
            EventType.TOOL_CALL_FAILED,
            EventType.TOOL_CALL_REJECTED,
        }:
            call_id = str(payload["tool_call_id"])
            if event_type == EventType.TOOL_CALL_REJECTED and payload.get(
                "pre_execution", False
            ):
                return replace(
                    state,
                    failed_tool_call_count=state.failed_tool_call_count + 1,
                    last_error=payload.get("reason") or state.last_error,
                )
            self._require_active_tool_call(state, payload)
            remaining = tuple(
                item for item in state.active_tool_call_ids if item != call_id
            )
            failed = state.failed_tool_call_count
            retry_counts = dict(state.tool_retry_counts)
            if event_type in {
                EventType.TOOL_CALL_FAILED,
                EventType.TOOL_CALL_REJECTED,
            }:
                failed += 1
            if event_type == EventType.TOOL_CALL_FAILED and payload.get(
                "retryable", False
            ):
                tool_name = str(payload["tool_name"])
                retry_counts[tool_name] = retry_counts.get(tool_name, 0) + 1
            return replace(
                state,
                active_tool_call_ids=remaining,
                failed_tool_call_count=failed,
                tool_retry_counts=tuple(sorted(retry_counts.items())),
                last_error=(payload.get("error") or state.last_error),
            )
        if event_type == EventType.TOOL_RESULT_RECORDED:
            self._require_active_or_known_tool_call(state, payload)
            message = _message_from_payload(payload)
            return replace(state, messages=state.messages + (message,))
        if event_type == EventType.BUDGET_EXCEEDED:
            return replace(state, last_error=payload.get("reason"))
        if event_type == EventType.CONTEXT_BUDGET_EXCEEDED:
            self._require_status(state, {RunStatus.RUNNING})
            return replace(
                state,
                last_error=(
                    payload.get("reason")
                    or "context budget exceeded"
                ),
            )
        if event_type == EventType.RUN_WAITING_FOR_USER:
            self._require_status(state, {RunStatus.RUNNING})
            return replace(
                state,
                status=RunStatus.WAITING_USER,
                waiting_reason=payload.get("reason"),
            )
        if event_type == EventType.RUN_COMPLETED:
            self._require_status(state, {RunStatus.RUNNING})
            return replace(
                state,
                status=RunStatus.COMPLETED,
                final_message=payload.get("final_message"),
                last_error=None,
                waiting_reason=None,
            )
        if event_type == EventType.RUN_FAILED:
            self._require_status(state, {RunStatus.RUNNING})
            return replace(
                state,
                status=RunStatus.FAILED,
                last_error=payload.get("error"),
            )
        if event_type == EventType.RUN_TERMINATED:
            self._require_status(state, {RunStatus.RUNNING})
            return replace(
                state,
                status=RunStatus.TERMINATED,
                last_error=payload.get("reason"),
            )
        if event_type in {
            EventType.MODEL_CALL_COMPLETED,
            EventType.MODEL_PROTOCOL_ERROR,
            EventType.RETRY_SCHEDULED,
        }:
            return state

        raise ValueError(f"unsupported event type: {event_type}")

    @staticmethod
    def _require_status(state: RunState, statuses: set[RunStatus]) -> None:
        if state.status not in statuses:
            expected = ", ".join(status.value for status in statuses)
            raise ValueError(
                f"event not valid in status {state.status.value}; expected {expected}"
            )

    @classmethod
    def _require_active(cls, state: RunState) -> None:
        cls._require_status(state, {RunStatus.RUNNING})

    @classmethod
    def _require_active_tool_call(
        cls,
        state: RunState,
        payload: dict[str, Any],
    ) -> None:
        cls._require_active(state)
        call_id = str(payload["tool_call_id"])
        if call_id not in state.active_tool_call_ids:
            raise ValueError(f"unknown active tool call id: {call_id}")

    @classmethod
    def _require_active_or_known_tool_call(
        cls,
        state: RunState,
        payload: dict[str, Any],
    ) -> None:
        cls._require_active(state)
        message = Message.from_dict(payload["message"])
        call_id = message.tool_call_id
        if call_id is None:
            raise ValueError("tool result message has no tool_call_id")
        known_call_ids = {
            call.id
            for message_item in state.messages
            if message_item.role == "assistant"
            for call in message_item.tool_calls
        }
        if call_id not in known_call_ids:
            raise ValueError(f"tool result references unknown tool call id: {call_id}")

