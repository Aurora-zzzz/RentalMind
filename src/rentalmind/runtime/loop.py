"""Single execution loop for the phase 1 runtime kernel."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Callable, Iterable
from typing import Any

from ..context.assembler import ContextAssembler
from ..context.compaction_models import RunContextCompactionState
from ..context.compactor import RunContextCompactor
from ..context.provider import ContextProvider
from ..llm.protocol import LLMClient
from ..memory.contracts import MemoryReader, MemoryWriter
from ..memory.models import MemoryQuery, MemoryReadResult, MemoryWriteRequest, WorkingTurn
from ..planning.compiler import PlanCompiler
from ..planning.models import Plan, PlanStepStatus
from ..planning.validator import PlanValidationError, PlanValidator
from ..tasks.models import TaskState, TaskStatus
from ..tasks.registry import TaskRegistry
from ..tasks.store import InMemoryTaskStore
from ..workflows.models import ConstraintPatch, TaskObservation
from ..tools.executor import ToolExecutor
from ..tools.registry import ToolRegistry
from ..tools.spec import ToolError, ToolResult
from ..understanding.complexity import (
    ComplexityClassifier,
    HeuristicComplexityClassifier,
)
from ..understanding.service import (
    RequestUnderstanding,
    RuleBasedRequestUnderstanding,
)
from .actions import ActionType, AgentAction
from .errors import (
    ModelProtocolError,
    RunNotFoundError,
    RunResumeConflict,
    RunResumeError,
)
from .events import EventLog, EventType
from .messages import Message, ToolCall
from .policy import AllowAllPolicy, ToolPolicy
from .persistence.codec import (
    canonical_state_hash,
    snapshot_for_state,
    state_from_dict,
    state_to_dict,
)
from .persistence.contracts import ActiveRunStore, SnapshotStore
from .persistence.in_memory import (
    InMemoryActiveRunStore,
    InMemoryRunLock,
    InMemorySnapshotStore,
)
from .persistence.models import SessionSnapshot
from .reducer import StateReducer
from .state import RunLimits, RunResult, RunState, RunStatus


Clock = Callable[[], float]
_DEFAULT_REQUEST_UNDERSTANDING = object()
logger = logging.getLogger(__name__)


class Runtime:
    """Owns state progression, understanding, model turns and capabilities."""

    def __init__(
        self,
        *,
        llm: LLMClient,
        registry: ToolRegistry,
        event_log: EventLog | None = None,
        policy: ToolPolicy | None = None,
        context_providers: Iterable[ContextProvider] | None = None,
        context_token_budget: int | None = None,
        context_compactor: RunContextCompactor | None = None,
        complexity_classifier: ComplexityClassifier | None = None,
        memory_reader: MemoryReader | None = None,
        memory_writer: MemoryWriter | None = None,
        request_understanding: RequestUnderstanding | None | object = (
            _DEFAULT_REQUEST_UNDERSTANDING
        ),
        plan_compiler: PlanCompiler | None = None,
        plan_validator: PlanValidator | None = None,
        snapshot_store: SnapshotStore | None = None,
        active_run_store: ActiveRunStore | None = None,
        run_lock: Any | None = None,
        task_store: Any | None = None,
        task_registry: TaskRegistry | None = None,
        clock: Clock = time.monotonic,
    ) -> None:
        self.llm = llm
        self.registry = registry
        self.event_log = event_log or EventLog()
        self.reducer = StateReducer()
        self.context_assembler = ContextAssembler(
            registry=registry,
            providers=context_providers,
            token_budget=context_token_budget,
        )
        self.context_compactor = context_compactor
        self.tool_executor = ToolExecutor(
            registry,
            policy=policy or AllowAllPolicy(),
        )
        self.complexity_classifier = (
            complexity_classifier or HeuristicComplexityClassifier()
        )
        self.memory_reader = memory_reader
        self.memory_writer = memory_writer
        # The default is deterministic and offline. Applications that want a
        # semantic one-shot model call can inject LLMRequestUnderstanding.
        # Passing None explicitly disables understanding and makes the skip
        # visible as an event when the complexity gate asks for it.
        self.request_understanding = (
            RuleBasedRequestUnderstanding()
            if request_understanding is _DEFAULT_REQUEST_UNDERSTANDING
            else request_understanding
        )
        self.plan_compiler = plan_compiler
        self.plan_validator = plan_validator or PlanValidator()
        self.snapshot_store = snapshot_store or InMemorySnapshotStore()
        self.active_run_store = active_run_store or InMemoryActiveRunStore()
        self.run_lock = run_lock or InMemoryRunLock()
        self.task_store = task_store or InMemoryTaskStore()
        self.task_registry = task_registry or TaskRegistry()
        self.clock = clock

    async def run(
        self,
        *,
        user_message: str,
        session_id: str = "default",
        user_id: str = "anonymous",
        limits: RunLimits | None = None,
        task_id: str | None = None,
        _resume_state: RunState | None = None,
    ) -> RunResult:
        state = _resume_state or RunState.create(
            user_message=user_message,
            session_id=session_id,
            user_id=user_id,
            limits=limits,
        )
        started_at = self.clock()
        if _resume_state is None:
            state = self._emit(
                state,
                EventType.RUN_CREATED,
                {
                    "run_id": state.run_id,
                    "original_user_message": state.original_user_message,
                    "user_id": state.user_id,
                    "limits": _limits_to_dict(state.limits),
                },
            )
            state = self._emit(state, EventType.RUN_STARTED, {})
            state = self._emit(
                state,
                EventType.USER_MESSAGE_APPENDED,
                {"message": Message.user(user_message).to_dict()},
            )
            try:
                state = await self._understand_if_needed(state)
            except asyncio.CancelledError:
                return await self._cancelled_result(
                    state,
                    reason="run cancelled during request understanding",
                )
            if state.status == RunStatus.RUNNING:
                state = self._ensure_agentic_task(state, requested_task_id=task_id)
        if state.status != RunStatus.RUNNING:
            state = await self._finish_memory(state)
            return RunResult.from_state(state)

        try:
            state, memory_result = await self._read_memory(state)
        except asyncio.CancelledError:
            return await self._cancelled_result(
                state,
                reason="run cancelled during memory read",
            )

        compaction_state = state.context_compaction or RunContextCompactionState()
        while state.status == RunStatus.RUNNING:
            if self._deadline_exceeded(state, started_at):
                state = self._terminate_budget(state, "run deadline exceeded")
                break
            if state.iteration_count >= state.limits.max_iterations:
                state = self._terminate_budget(state, "maximum model iterations exceeded")
                break

            task_state = self._task_state_for_run(state)
            compaction_projection = None
            if self.context_compactor is not None:
                # First measure the complete context.  The compactor receives
                # the canonical transcript and returns only a view for this
                # model turn; RunState itself is never truncated.
                measured_context = self.context_assembler.build(
                    state,
                    memory_result=memory_result,
                    task_state=task_state,
                    apply_budget=False,
                    preserve_transcript=True,
                )
                if self.context_compactor.should_compact(
                    state=state,
                    context=measured_context,
                    compaction_state=compaction_state,
                ):
                    state = self._emit(
                        state,
                        EventType.CONTEXT_COMPACTION_STARTED,
                        {
                            "iteration": state.iteration_count + 1,
                            "before_estimated_tokens": measured_context.estimated_tokens,
                            "message_count": len(state.messages),
                        },
                    )
                    compaction_projection, compaction_state = (
                        await self.context_compactor.compact(
                            state=state,
                            context=measured_context,
                            compaction_state=compaction_state,
                        )
                    )
                    if compaction_projection.fallback_used:
                        state = self._emit(
                            state,
                            EventType.CONTEXT_COMPACTION_FAILED,
                            {
                                "iteration": state.iteration_count + 1,
                                "reason": compaction_projection.metadata.get(
                                    "error", "summary fallback used"
                                ),
                                "fallback_used": True,
                            },
                        )
                    else:
                        state = self._emit(
                            state,
                            EventType.CONTEXT_COMPACTION_COMPLETED,
                            {
                                "iteration": state.iteration_count + 1,
                                "after_estimated_tokens": compaction_projection.estimated_tokens,
                                "dropped_message_count": compaction_projection.dropped_message_count,
                                "summary_version": compaction_state.summary_version,
                                "covered_event_seq": compaction_state.covered_event_seq,
                                "compaction_state": compaction_state.to_dict(),
                                "summary_usage": compaction_projection.metadata.get(
                                    "summary_usage"
                                ),
                                "summary_provider_metadata": compaction_projection.metadata.get(
                                    "summary_provider_metadata", {}
                                ),
                            },
                        )
                    context = self.context_assembler.build(
                        state,
                        memory_result=memory_result,
                        task_state=task_state,
                        transcript_messages=compaction_projection.messages,
                        preserve_transcript=True,
                    )
                else:
                    context = self.context_assembler.build(
                        state,
                        memory_result=memory_result,
                        task_state=task_state,
                        preserve_transcript=True,
                    )
            else:
                context = self.context_assembler.build(
                    state,
                    memory_result=memory_result,
                    task_state=task_state,
                )

            if (
                self.context_compactor is not None
                and context.estimated_tokens
                > self.context_compactor.budget.usable_tokens
            ):
                state = self._emit(
                    state,
                    EventType.CONTEXT_BUDGET_EXCEEDED,
                    {
                        "iteration": state.iteration_count + 1,
                        "estimated_tokens": context.estimated_tokens,
                        "usable_tokens": self.context_compactor.budget.usable_tokens,
                    },
                )
                state = self._terminate_budget(
                    state,
                    "context budget exceeded after compaction",
                )
                break
            state = self._emit(
                state,
                EventType.CONTEXT_SNAPSHOT_CREATED,
                {
                    "iteration": state.iteration_count + 1,
                    "providers": list(context.provider_names),
                    "omitted_providers": list(context.omitted_providers),
                    "token_budget": context.token_budget,
                    "estimated_tokens": context.estimated_tokens,
                    "compacted": compaction_projection is not None,
                    "compaction_fallback": (
                        compaction_projection.fallback_used
                        if compaction_projection is not None
                        else False
                    ),
                },
            )
            state = self._emit(
                state,
                EventType.CAPABILITY_CANDIDATES_RESOLVED,
                {
                    "iteration": state.iteration_count + 1,
                    "candidate_names": [
                        schema["name"] for schema in context.tool_schemas
                    ],
                },
            )
            state = self._emit(
                state,
                EventType.MODEL_TURN_STARTED,
                {
                    "iteration": state.iteration_count + 1,
                    "message_count": len(context.messages),
                    "available_tool_names": [
                        schema["name"] for schema in context.tool_schemas
                    ],
                },
            )

            try:
                response = await self.llm.respond(
                    messages=context.messages,
                    context=context,
                )
                state = self._emit(
                    state,
                    EventType.MODEL_CALL_COMPLETED,
                    {
                        "iteration": state.iteration_count,
                        "finish_reason": response.finish_reason,
                        "usage": (
                            {
                                "input_tokens": response.usage.input_tokens,
                                "output_tokens": response.usage.output_tokens,
                            }
                            if response.usage is not None
                            else None
                        ),
                        "provider_metadata": response.provider_metadata,
                    },
                )
                action = response.action
                self._validate_action(action)
            except asyncio.CancelledError:
                return await self._cancelled_result(
                    state,
                    reason="run cancelled during model call",
                )
            except Exception as exc:  # noqa: BLE001 - normalize model failures
                state = self._emit(
                    state,
                    EventType.MODEL_PROTOCOL_ERROR,
                    {"error": str(exc)},
                )
                recovery_call = self._protocol_recovery_call(state, context)
                if recovery_call is not None:
                    # One bounded Runtime recovery is allowed when the model
                    # failed after a successful prerequisite in an explicit
                    # ordered capability contract.  The synthetic call is
                    # recorded as an assistant tool-use message and follows
                    # the same registry, policy, budget and EventLog path.
                    state = self._emit(
                        state,
                        EventType.ASSISTANT_RESPONSE_RECORDED,
                        {
                            "message": Message.assistant(
                                tool_calls=(recovery_call,)
                            ).to_dict()
                        },
                    )
                    state = self._emit(
                        state,
                        EventType.RUNTIME_DECISION_RECORDED,
                        {
                            "action_type": ActionType.CALL_CAPABILITY.value,
                            "accepted": True,
                            "target_capability": recovery_call.name,
                            "target_capabilities": [recovery_call.name],
                            "tool_call_id": recovery_call.id,
                            "tool_call_ids": [recovery_call.id],
                            "reason": "bounded recovery after model protocol error",
                            "source": "runtime_recovery",
                        },
                    )
                    state = await self._execute_tool_calls(
                        state,
                        (recovery_call,),
                        started_at=started_at,
                    )
                    continue
                state = self._emit(
                    state,
                    EventType.RUN_FAILED,
                    {"error": f"model protocol error: {exc}"},
                )
                break

            assistant_message = self._assistant_message(action)
            state = self._emit(
                state,
                EventType.ASSISTANT_RESPONSE_RECORDED,
                {"message": assistant_message.to_dict()},
            )
            state = self._emit(
                state,
                EventType.RUNTIME_DECISION_RECORDED,
                {
                    "action_type": action.type.value,
                    "accepted": True,
                    "target_capability": (
                        action.tool_calls[0].name if action.tool_calls else None
                    ),
                    "target_capabilities": [
                        call.name for call in action.tool_calls
                    ],
                    "tool_call_id": (
                        action.tool_calls[0].id if action.tool_calls else None
                    ),
                    "tool_call_ids": [call.id for call in action.tool_calls],
                    "reason": action.reason,
                },
            )

            if action.type == ActionType.FINAL_ANSWER:
                state = self._complete_task(state)
                state = self._emit(
                    state,
                    EventType.RUN_COMPLETED,
                    {"final_message": action.content or ""},
                )
                break
            if action.type == ActionType.STOP:
                state = self._emit(
                    state,
                    EventType.RUN_TERMINATED,
                    {"reason": action.reason or "stopped by model"},
                )
                break
            if action.type == ActionType.ASK_USER:
                state = self._mark_task_waiting(state, action.question or "additional input required")
                state = self._emit(
                    state,
                    EventType.RUN_WAITING_FOR_USER,
                    {"reason": action.question or "additional input required"},
                )
                break
            if action.type == ActionType.UPDATE_PLAN:
                try:
                    state = self._apply_model_plan_update(state, action)
                except Exception as exc:  # noqa: BLE001 - normalize invalid plan patches
                    state = self._emit(
                        state,
                        EventType.PLAN_COMPILATION_FAILED,
                        {"error": str(exc), "source": "model_plan_update"},
                    )
                    state = self._emit(
                        state,
                        EventType.RUN_FAILED,
                        {"error": f"invalid plan update: {exc}"},
                    )
                    break
                continue
            if action.type == ActionType.UPDATE_TASK:
                try:
                    state = self._apply_task_update(state, action)
                except Exception as exc:  # noqa: BLE001 - normalize invalid task patches
                    state = self._fail_task(state, reason=str(exc))
                    state = self._emit(
                        state,
                        EventType.TASK_ADAPTATION_APPLIED,
                        {
                            "task_id": state.task_id,
                            "task_status": TaskStatus.FAILED.value,
                            "accepted": False,
                            "error": str(exc),
                        },
                    )
                    state = self._emit(
                        state,
                        EventType.RUN_FAILED,
                        {"error": f"invalid task update: {exc}"},
                    )
                    break
                continue
            if action.type != ActionType.CALL_CAPABILITY:
                state = self._emit(
                    state,
                    EventType.RUN_FAILED,
                    {"error": f"unsupported phase 1 action: {action.type.value}"},
                )
                break

            try:
                state = await self._execute_tool_calls(
                    state,
                    action.tool_calls,
                    started_at=started_at,
                )
            except asyncio.CancelledError:
                return await self._cancelled_result(
                    state,
                    reason="run cancelled during capability execution",
                )

        state = await self._finish_memory(state)
        return RunResult.from_state(state)

    async def resume(
        self,
        *,
        run_id: str,
        user_message: str,
        session_id: str,
        user_id: str,
    ) -> RunResult:
        """Resume one persisted ``WAITING_USER`` Run.

        The original Run identity, transcript, IntentSet and Plan are retained.
        Only a ``RunResumed`` event and the new user message are appended before
        entering the same Runtime loop used by a newly created Run.
        """

        if not user_message.strip():
            raise RunResumeError("resume message must not be empty")
        if not self.run_lock.acquire(run_id):
            raise RunResumeConflict(f"run {run_id} is already being progressed")
        lease_heartbeat = asyncio.create_task(self._lease_heartbeat(run_id))
        try:
            state = self._restore_state(run_id)
            if state.session_id != session_id or state.user_id != user_id:
                raise RunResumeError("run ownership does not match session/user")
            if state.status != RunStatus.WAITING_USER:
                raise RunResumeError(
                    f"run {run_id} is not resumable from status {state.status.value}"
                )
            state = self._emit(state, EventType.RUN_RESUMED, {})
            state = self._emit(
                state,
                EventType.USER_MESSAGE_APPENDED,
                {"message": Message.user(user_message).to_dict()},
            )
            return await self.run(
                user_message=user_message,
                session_id=session_id,
                user_id=user_id,
                _resume_state=state,
            )
        finally:
            lease_heartbeat.cancel()
            try:
                await lease_heartbeat
            except asyncio.CancelledError:
                pass
            self.run_lock.release(run_id)

    async def _lease_heartbeat(self, run_id: str) -> None:
        """Renew a distributed resume lease while the Runtime is executing.

        A lost lease is logged and the loop stops renewing; the owning Runtime
        still finishes its bounded operation and the caller can inspect the
        resulting EventLog.  This avoids claiming exactly-once semantics while
        preventing normal runs from expiring a healthy lease mid-execution.
        """

        renew = getattr(self.run_lock, "renew", None)
        if not callable(renew):
            return
        ttl = max(1.0, float(getattr(self.run_lock, "ttl_seconds", 60)))
        interval = max(0.25, min(ttl / 3.0, 5.0))
        while True:
            await asyncio.sleep(interval)
            try:
                if not renew(run_id):
                    logger.warning("Run lease lost before completion: %s", run_id)
                    return
            except Exception:  # noqa: BLE001 - lease renewal must not crash cleanup
                logger.exception("Run lease renewal failed: %s", run_id)
                return

    def _restore_state(self, run_id: str) -> RunState:
        """Restore a Run from snapshot plus the Event Log tail."""

        snapshot = self.snapshot_store.load(run_id)
        events = self.event_log.for_run(run_id)
        if not events:
            raise RunNotFoundError(f"run {run_id} was not found")

        state: RunState
        start_seq = 0
        if snapshot is not None:
            try:
                if snapshot.run_id != run_id:
                    raise ValueError("snapshot run_id mismatch")
                state = state_from_dict(snapshot.state)
                if state.run_id != run_id:
                    raise ValueError("snapshot state run_id mismatch")
                if canonical_state_hash(state) != snapshot.state_hash:
                    raise ValueError("snapshot state hash mismatch")
                if state.last_event_seq != snapshot.last_event_seq:
                    raise ValueError("snapshot sequence mismatch")
                start_seq = snapshot.last_event_seq
            except Exception as exc:  # noqa: BLE001 - fall back to event replay
                logger.warning("Ignoring invalid Run snapshot %s: %s", run_id, exc)
                state = self._initial_state_from_events(events)
                start_seq = 0
        else:
            state = self._initial_state_from_events(events)

        for event in events:
            if event.seq <= start_seq:
                continue
            state = self.reducer.apply(state, event)
        return state

    @staticmethod
    def _initial_state_from_events(events) -> RunState:
        first = events[0]
        if first.type != EventType.RUN_CREATED:
            raise RunResumeError("Run event log does not start with RunCreated")
        payload = first.payload
        raw_limits = payload.get("limits") or {}
        original_user_message = str(payload.get("original_user_message", ""))
        if not original_user_message:
            for event in events[1:]:
                if event.type != EventType.USER_MESSAGE_APPENDED:
                    continue
                raw_message = event.payload.get("message")
                if isinstance(raw_message, dict):
                    candidate = Message.from_dict(raw_message).content
                    if isinstance(candidate, str):
                        original_user_message = candidate
                        break
        return RunState(
            run_id=first.run_id,
            session_id=first.session_id,
            original_user_message=original_user_message,
            user_id=str(payload.get("user_id", "anonymous")),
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
        )

    async def _cancelled_result(self, state: RunState, *, reason: str) -> RunResult:
        """Turn external cancellation into an auditable terminal Run result."""

        if state.status == RunStatus.RUNNING:
            state = self._cancel_active_tool_calls(state, reason)
            state = self._terminate_budget(state, reason)
        state = await self._finish_memory(state)
        return RunResult.from_state(state)

    def _cancel_active_tool_calls(self, state: RunState, reason: str) -> RunState:
        """Close in-flight calls so every accepted call has a tool result."""

        requested_names = {
            str(event.payload.get("tool_call_id")): str(
                event.payload.get("tool_name", "unknown")
            )
            for event in self.event_log.for_run(state.run_id)
            if event.type == EventType.TOOL_CALL_REQUESTED
        }
        for call_id in tuple(state.active_tool_call_ids):
            state = self._record_tool_result(
                state,
                ToolResult(
                    tool_call_id=call_id,
                    tool_name=requested_names.get(call_id, "unknown"),
                    status="error",
                    error=ToolError(
                        code="cancelled",
                        message=reason,
                        retryable=False,
                    ),
                ),
            )
        return state

    def inspect(self, *, run_id: str, user_id: str | None = None, session_id: str | None = None) -> RunResult:
        """Read a persisted Run projection without changing it."""

        state = self._restore_state(run_id)
        if user_id is not None and state.user_id != user_id:
            raise RunResumeError("run ownership does not match user")
        if session_id is not None and state.session_id != session_id:
            raise RunResumeError("run ownership does not match session")
        return RunResult.from_state(state)

    def recover_orphaned_runs(self) -> int:
        """Safely terminate persisted Runs left in ``RUNNING`` after restart.

        A running model/tool call cannot be replayed safely without idempotent
        capability effects.  This startup policy closes those Runs with an
        explicit termination event; ``WAITING_USER`` Runs remain resumable.
        """

        run_ids = getattr(self.event_log, "run_ids", lambda: ())()
        recovered = 0
        for run_id in run_ids:
            try:
                state = self._restore_state(run_id)
            except Exception as exc:  # noqa: BLE001 - one corrupt run must not block startup
                logger.warning("Unable to inspect persisted Run %s: %s", run_id, exc)
                continue
            if state.status == RunStatus.WAITING_USER:
                # The active index is a rebuildable projection.  Recreate it
                # on startup so a process crash between the snapshot/event
                # append and index write cannot strand a resumable Run.
                try:
                    self.active_run_store.set_active_run(
                        user_id=state.user_id,
                        session_id=state.session_id,
                        run_id=run_id,
                    )
                except Exception as exc:  # noqa: BLE001 - one index failure is isolated
                    logger.warning("Unable to restore waiting Run index %s: %s", run_id, exc)
                continue
            if state.status != RunStatus.RUNNING:
                continue
            if not self.run_lock.acquire(run_id):
                continue
            try:
                current = self._restore_state(run_id)
                if current.status == RunStatus.RUNNING:
                    self._emit(
                        current,
                        EventType.RUN_TERMINATED,
                        {"reason": "process_restart_recovery"},
                    )
                    recovered += 1
            finally:
                self.run_lock.release(run_id)
        return recovered

    async def _finish_memory(self, state: RunState) -> RunState:
        """Finish Memory writing even if the caller cancels the Runtime task."""

        write_task = asyncio.create_task(self._write_memory(state))
        try:
            return await asyncio.shield(write_task)
        except asyncio.CancelledError:
            # ``shield`` keeps the write task alive. Await it so the terminal
            # Run remains consistent before returning a cancelled result.
            try:
                return await write_task
            except Exception:  # noqa: BLE001 - Memory remains degradable
                return state

    async def _read_memory(
        self,
        state: RunState,
    ) -> tuple[RunState, MemoryReadResult | None]:
        """Read one immutable memory snapshot for all model turns in this Run."""
        if self.memory_reader is None:
            return state, None
        intent_types = ()
        if state.intent_set is not None:
            intent_types = tuple(intent.type for intent in state.intent_set.intents)
        query = MemoryQuery(
            user_id=state.user_id,
            session_id=state.session_id,
            query_text=state.original_user_message,
            intent_types=intent_types,
        )
        try:
            result = await self.memory_reader.read(query)
            state = self._emit(
                state,
                EventType.MEMORY_READ_COMPLETED,
                result.to_dict(),
            )
            return state, result
        except Exception as exc:  # noqa: BLE001 - memory is a degradable boundary
            # The memory read is deliberately non-fatal.  The event still
            # makes the degraded path auditable, while the main model loop
            # receives no memory context.
            state = self._emit(
                state,
                EventType.MEMORY_READ_FAILED,
                {"error_type": type(exc).__name__, "retryable": True},
            )
            return state, None

    async def _write_memory(self, state: RunState) -> RunState:
        """Persist one post-run memory request after business execution ends."""
        if self.memory_writer is None:
            return state
        request = self._memory_write_request(state)
        try:
            result = await self.memory_writer.write(request)
            if result.overall_status in {"ok", "skipped"}:
                state = self._emit(
                    state,
                    EventType.MEMORY_WRITE_COMPLETED,
                    result.to_dict(),
                )
            else:
                state = self._emit(
                    state,
                    EventType.MEMORY_WRITE_FAILED,
                    result.to_dict(),
                )
            state = self._emit_memory_layer_events(state, result.to_dict())
            return state
        except Exception as exc:  # noqa: BLE001 - Memory is a degradable boundary
            return self._emit(
                state,
                EventType.MEMORY_WRITE_FAILED,
                {
                    "error_type": type(exc).__name__,
                    "retryable": True,
                },
            )

    def _memory_write_request(self, state: RunState) -> MemoryWriteRequest:
        turns: list[WorkingTurn] = []
        source_event_ids: list[str] = []
        message_events = {
            EventType.USER_MESSAGE_APPENDED,
            EventType.ASSISTANT_RESPONSE_RECORDED,
            EventType.TOOL_RESULT_RECORDED,
        }
        for event in self.event_log.for_run(state.run_id):
            if event.type not in message_events:
                continue
            payload = event.payload.get("message")
            if not isinstance(payload, dict):
                continue
            message = Message.from_dict(payload)
            turns.append(
                WorkingTurn(
                    role=message.role,
                    content=message.content,
                    source_event_id=event.event_id,
                    metadata={
                        key: value
                        for key, value in {
                            "tool_call_id": message.tool_call_id,
                            "name": message.name,
                        }.items()
                        if value is not None
                    },
                )
            )
            source_event_ids.append(event.event_id)
        return MemoryWriteRequest(
            user_id=state.user_id,
            session_id=state.session_id,
            turns=tuple(turns),
            source_event_ids=tuple(source_event_ids),
            run_status=state.status.value,
            allow_durable_extraction=state.status is RunStatus.COMPLETED,
            covered_event_seq=state.last_event_seq,
        )

    def _emit_memory_layer_events(
        self,
        state: RunState,
        result: dict[str, Any],
    ) -> RunState:
        details = result.get("details", {})
        counts = result.get("written_counts", {})
        statuses = result.get("layer_status", {})
        if counts.get("summary", 0) and statuses.get("summary") == "ok":
            state = self._emit(
                state,
                EventType.MEMORY_SUMMARY_UPDATED,
                details.get("summary", {}),
            )
        if counts.get("profile", 0) and statuses.get("profile") == "ok":
            state = self._emit(
                state,
                EventType.MEMORY_PROFILE_UPDATED,
                details.get("profile", {}),
            )
        if counts.get("episodic", 0) and statuses.get("episodic") == "ok":
            state = self._emit(
                state,
                EventType.MEMORY_EPISODIC_RECORDED,
                details.get("episodic", {}),
            )
        return state

    async def _understand_if_needed(self, state: RunState) -> RunState:
        decision = self.complexity_classifier.classify(state.original_user_message)
        state = self._emit(
            state,
            EventType.REQUEST_COMPLEXITY_CLASSIFIED,
            decision.to_dict(),
        )
        if not decision.needs_understanding:
            return state

        if self.request_understanding is None:
            return self._emit(
                state,
                EventType.REQUEST_UNDERSTANDING_SKIPPED,
                {"reason": "request understanding is disabled"},
            )

        state = self._emit(
            state,
            EventType.REQUEST_UNDERSTANDING_STARTED,
            {
                "primary_class": decision.primary_class.value,
                "reasons": list(decision.reasons),
            },
        )
        try:
            intent_set = await self.request_understanding.understand(
                user_message=state.original_user_message,
                session_id=state.session_id,
            )
            state = self._emit(
                state,
                EventType.REQUEST_UNDERSTANDING_COMPLETED,
                {"intent_set": intent_set.to_dict()},
            )
            return self._compile_plan_if_needed(state, decision, intent_set)
        except Exception as exc:  # noqa: BLE001 - normalize bounded understanding failures
            state = self._emit(
                state,
                EventType.REQUEST_UNDERSTANDING_FAILED,
                {"error": str(exc)},
            )
            return self._emit(
                state,
                EventType.RUN_FAILED,
                {"error": f"request understanding failed: {exc}"},
            )

    def _compile_plan_if_needed(self, state, decision, intent_set):
        """Compile and validate a plan without creating another execution loop."""

        if self.plan_compiler is None:
            return state
        if state.task_id is not None or (
            self.task_registry.resolve("rental_hunt") is not None
            and self._should_start_agentic_task(state)
        ):
            return self._emit(
                state,
                EventType.PLAN_COMPILATION_SKIPPED,
                {"reason": "bounded Agentic Task owns adaptive execution"},
            )
        needs_plan = (
            decision.primary_class.value == "multi_step"
            or len(intent_set.intents) > 1
            or any(item.relation.value == "depends_on" for item in intent_set.relations)
        )
        if not needs_plan:
            return self._emit(
                state,
                EventType.PLAN_COMPILATION_SKIPPED,
                {"reason": "intent set does not require multiple execution steps"},
            )
        state = self._emit(
            state,
            EventType.PLAN_COMPILATION_STARTED,
            {"intent_count": len(intent_set.intents)},
        )
        try:
            plan = self.plan_compiler.compile(
                user_message=state.original_user_message,
                intent_set=intent_set,
            )
            if plan is None:
                return self._emit(
                    state,
                    EventType.PLAN_COMPILATION_SKIPPED,
                    {"reason": "compiler determined that no plan is required"},
                )
            self.plan_validator.validate(plan, registry=self.registry)
            return self._emit(
                state,
                EventType.PLAN_CREATED,
                {
                    "plan": plan.to_dict(),
                    "current_step_id": plan.current_step.step_id if plan.current_step else None,
                },
            )
        except Exception as exc:  # noqa: BLE001 - normalize compiler failures
            state = self._emit(
                state,
                EventType.PLAN_COMPILATION_FAILED,
                {"error": str(exc)},
            )
            return self._emit(
                state,
                EventType.RUN_FAILED,
                {"error": f"plan compilation failed: {exc}"},
            )

    async def _execute_single_tool(
        self,
        state: RunState,
        call: ToolCall,
        *,
        started_at: float,
    ) -> RunState:
        selected_spec = self.registry.resolve(call.name)
        state = self._emit(
            state,
            EventType.CAPABILITY_SELECTION_RECORDED,
            {
                "name": call.name,
                "version": selected_spec.version if selected_spec else None,
                "resolved": selected_spec is not None,
            },
        )
        if state.tool_call_count >= state.limits.max_tool_calls:
            state = self._emit_pre_execution_rejection(
                state,
                call,
                reason="maximum tool calls exceeded",
            )
            return self._terminate_budget(state, "maximum tool calls exceeded")

        if self._deadline_exceeded(state, started_at):
            state = self._emit_pre_execution_rejection(
                state,
                call,
                reason="run deadline exceeded",
            )
            return self._terminate_budget(state, "run deadline exceeded")

        retry_count = state.retry_count_for(call.name)
        if retry_count > state.limits.max_retries_per_tool:
            return self._emit_pre_execution_rejection(
                state,
                call,
                reason=(
                    f"maximum retries exceeded for tool {call.name}: "
                    f"{state.limits.max_retries_per_tool}"
                ),
                error_code="retry_budget_exceeded",
            )
        if retry_count > 0:
            state = self._emit(
                state,
                EventType.RETRY_SCHEDULED,
                {
                    "tool_name": call.name,
                    "retry_number": retry_count,
                },
            )

        blocked_reason = self._capability_block_reason(state, call)
        if blocked_reason is not None:
            # A stale provider schema or a model-generated follow-up must not
            # turn a known upstream failure into a malformed-argument retry
            # loop.  Keep the rejection in the transcript so the model can
            # explain the degraded/unknown state, while Runtime remains the
            # only component that decides the capability is unavailable.
            return self._emit_pre_execution_rejection(
                state,
                call,
                reason=blocked_reason,
                error_code="capability_blocked",
            )

        call = self._enrich_contract_reference(state, call)

        state = self._update_plan_step_for_tool(
            state,
            call,
            status=PlanStepStatus.RUNNING,
            reason="Runtime accepted the capability for the current plan step",
        )
        state = self._emit(
            state,
            EventType.TOOL_CALL_REQUESTED,
            {
                "tool_call_id": call.id,
                "tool_name": call.name,
                "arguments": call.arguments,
                "iteration": state.iteration_count,
            },
        )

        try:
            prepared, rejection = await self.tool_executor.prepare(
                run_id=state.run_id,
                call=call,
                user_id=state.user_id,
                session_id=state.session_id,
            )
        except asyncio.CancelledError:
            state = self._record_tool_result(
                state,
                self._cancelled_tool_result(call, "run cancelled during capability preparation"),
            )
            return self._terminate_budget(
                state,
                "run cancelled during capability preparation",
            )
        if rejection is not None:
            state = self._record_tool_result(state, rejection)
            if (
                rejection.error is not None
                and rejection.error.code == "invalid_arguments"
                and self._invalid_argument_rejections(state.run_id, call.name) > 1
            ):
                # One model correction is enough to avoid an unbounded
                # malformed-argument loop.  The second rejection remains in
                # EventLog/messages, then the Runtime closes the Run while
                # retaining every earlier successful result.
                return self._terminate_budget(
                    state,
                    f"parameter repair limit exceeded for tool {call.name}",
                ) if not (
                    call.name == "recommend_rental_listings"
                    and self._has_successful_tool(state, "search_rental_listings")
                ) else self._complete_degraded_tool_run(
                    state,
                    "recommendation arguments remained invalid after one bounded repair; search results are retained and no recommendation is claimed",
                )
            if not rejection.retryable:
                state = self._update_plan_step_for_tool(
                    state,
                    call,
                    status=PlanStepStatus.BLOCKED,
                    reason="Tool validation or policy rejection blocked the plan step",
                )
            return state

        assert prepared is not None
        state = self._emit(
            state,
            EventType.TOOL_CALL_STARTED,
            {"tool_call_id": call.id, "tool_name": call.name},
        )
        try:
            result = await self.tool_executor.execute_prepared(
                prepared,
                timeout_seconds=min(
                    prepared.spec.timeout_seconds,
                    state.limits.default_tool_timeout_seconds,
                ),
            )
        except asyncio.CancelledError:
            state = self._record_tool_result(
                state,
                self._cancelled_tool_result(call, "run cancelled during capability execution"),
            )
            return self._terminate_budget(
                state,
                "run cancelled during capability execution",
            )
        state = self._record_tool_result(state, result)
        state = self._observe_task_after_tool(state, result)
        if result.status == "success":
            state = self._update_plan_step_for_tool(
                state,
                call,
                status=PlanStepStatus.COMPLETED,
                reason="Tool result satisfied the plan step",
            )
        elif not result.retryable:
            state = self._update_plan_step_for_tool(
                state,
                call,
                status=PlanStepStatus.BLOCKED,
                reason="Non-retryable tool result blocked the plan step",
            )
        if state.failed_tool_call_count > state.limits.max_failed_tool_calls:
            return self._terminate_budget(
                state,
                "maximum failed tool calls exceeded",
            )
        if self._deadline_exceeded(state, started_at):
            return self._terminate_budget(state, "run deadline exceeded")
        return state

    @staticmethod
    def _capability_block_reason(state: RunState, call: ToolCall) -> str | None:
        """Return a dependency-boundary reason for a capability call.

        Evidence reports require a successful public-evidence search.  The
        rule is enforced again at execution time because model providers can
        reuse a previous tool schema or emit a stale call even after the next
        ContextSnapshot has filtered it out.
        """

        # Provider failures are terminal for the current Run.  A stale model
        # schema may nevertheless repeat the same search on a later turn;
        # reject it before it consumes another tool budget unit.
        if call.name in {"search_public_evidence", "search_rental_knowledge"}:
            if call.name == "search_rental_knowledge":
                text = state.original_user_message
                dependent_recommend_contract = bool(
                    re.search(r"推荐.{0,50}(?:合同|租约|审查|审核)", text, re.I)
                )
                explicit_knowledge = bool(
                    re.search(
                        r"一般规则|知识库|政策|押金规则|退租规则|"
                        r"(?:解释|说明|讲讲).{0,12}(?:规则|政策)",
                        text,
                        re.I,
                    )
                )
                if dependent_recommend_contract and not explicit_knowledge:
                    return "knowledge search is blocked because the user did not request general rules"
            for message in state.messages:
                if message.role != "tool" or message.name != call.name:
                    continue
                if not isinstance(message.content, dict):
                    continue
                error = message.content.get("error")
                if (
                    message.content.get("status") != "success"
                    and isinstance(error, dict)
                    and error.get("retryable") is False
                    and error.get("code") in {"provider_failure", "timeout", "permanent"}
                ):
                    return f"{call.name} is blocked after a non-retryable provider failure"
            return None
        if call.name in {"search_rental_listings", "recommend_rental_listings"}:
            text = state.original_user_message
            has_rental_topic = bool(re.search(r"找|推荐|租房|房子", text, re.I))
            has_constraint = bool(
                re.search(r"预算|元|城市|区域|区|室|卧|地铁|整租|合租|合同|风险|清单", text, re.I)
            )
            has_explicit_search_flow = bool(
                re.search(r"先.{0,40}(?:搜索|查找|查询|查).{0,40}(?:再|然后|之后).*(?:推荐|排序)", text, re.I)
                or re.search(r"原始搜索|只查|只搜索|搜索库存|搜房源|查询库存", text, re.I)
                or re.search(r"推荐房源后|推荐.{0,20}(?:再|然后|之后)查(?:公开投诉|证据)", text, re.I)
            )
            if has_rental_topic and not has_constraint and not has_explicit_search_flow:
                return "rental search/recommendation is blocked until usable constraints are provided"
            return None
        if call.name != "build_listing_verification_report":
            return None
        for message in state.messages:
            if message.role != "tool" or message.name != "search_public_evidence":
                continue
            if not isinstance(message.content, dict):
                continue
            if message.content.get("status") == "success":
                return None
            # A deliberately supplied degraded report is a valid partial
            # result.  Only block stale/incomplete follow-ups, which would
            # otherwise enter the generic invalid-argument repair loop.
            required = {
                "listing",
                "evidence",
                "search_status",
                "searches_performed",
            }
            if required.issubset(call.arguments) and call.arguments.get(
                "search_status"
            ) in {"failed", "timeout", "no_match"}:
                return None
            return "verification report blocked because public evidence search did not succeed"
        return None

    @staticmethod
    def _has_successful_tool(state: RunState, tool_name: str) -> bool:
        return any(
            message.role == "tool"
            and message.name == tool_name
            and isinstance(message.content, dict)
            and message.content.get("status") == "success"
            for message in state.messages
        )

    @staticmethod
    def _enrich_contract_reference(state: RunState, call: ToolCall) -> ToolCall:
        """Resolve an explicit A/B/C reference before contract review.

        The model remains responsible for choosing the contract capability and
        writing the contract text.  Runtime only fills a missing stable alias
        when the same user request explicitly names A/B/C and a successful
        recommendation already established the current candidate set.
        """

        if call.name != "review_rental_contract":
            return call
        if not Runtime._has_successful_tool(state, "recommend_rental_listings"):
            return call
        text = state.original_user_message
        match = re.search(r"(?<![A-Za-z0-9])([ABC])(?![A-Za-z0-9])", text, re.I)
        if match is None:
            return call
        arguments = dict(call.arguments)
        arguments["listing_ref"] = match.group(1).upper()
        # A model may copy the contract rent into listing_snapshot. Once this
        # request has already produced a canonical recommendation, that would
        # hide the actual listing-vs-contract difference. Resolve the stable
        # alias against the recommendation instead.
        arguments.pop("listing_snapshot", None)
        return ToolCall(
            id=call.id,
            name=call.name,
            arguments=arguments,
        )

    def _complete_degraded_tool_run(self, state: RunState, message: str) -> RunState:
        """Complete with an explicit partial-result disclaimer after bounded repair."""

        state = self._emit(
            state,
            EventType.ASSISTANT_RESPONSE_RECORDED,
            {"message": Message.assistant(message).to_dict()},
        )
        return self._emit(
            state,
            EventType.RUN_COMPLETED,
            {"final_message": message},
        )

    def _invalid_argument_rejections(self, run_id: str, tool_name: str) -> int:
        return sum(
            1
            for event in self.event_log.for_run(run_id)
            if event.type == EventType.TOOL_CALL_REJECTED
            and event.payload.get("tool_name") == tool_name
            and event.payload.get("error") == "invalid_arguments"
        )

    def _protocol_recovery_call(self, state: RunState, context) -> ToolCall | None:
        """Build at most one deterministic follow-up for an ordered contract."""

        if sum(
            event.type == EventType.MODEL_PROTOCOL_ERROR
            for event in self.event_log.for_run(state.run_id)
        ) > 1:
            return None
        required = tuple(getattr(context, "required_capabilities", ()) or ())
        if not required:
            return None
        successful: dict[str, dict[str, Any]] = {}
        for message in state.messages:
            if (
                message.role == "tool"
                and message.name
                and isinstance(message.content, dict)
                and message.content.get("status") == "success"
            ):
                output = message.content.get("output")
                successful[message.name] = output if isinstance(output, dict) else {}
        next_name = next((name for name in required if name not in successful), None)
        if next_name != "recommend_rental_listings":
            return None
        search_output = successful.get("search_rental_listings") or {}
        listings = search_output.get("listings")
        if not isinstance(listings, list):
            return None
        listing_ids = [
            str(item.get("listing_id"))
            for item in listings
            if isinstance(item, dict) and item.get("listing_id")
        ]
        if not listing_ids:
            return None
        return ToolCall(
            id=f"runtime-recovery-{state.run_id[:8]}-{state.iteration_count + 1}",
            name=next_name,
            arguments={
                "candidate_listing_ids": listing_ids[:20],
                "recommendation_limit": 3,
            },
        )

    async def _execute_tool_calls(
        self,
        state: RunState,
        calls: tuple[ToolCall, ...],
        *,
        started_at: float,
    ) -> RunState:
        """Execute all calls from one model turn in deterministic order.

        The provider protocol allows an assistant turn to contain multiple
        tool-use blocks.  Runtime keeps execution sequential so every call
        still passes through the same budget, policy, validation, timeout and
        Event Log path.  A budget or terminal failure stops the remaining
        calls; the already-recorded assistant tool-call message remains the
        canonical audit of what the model requested.
        """

        for call in calls:
            if state.status != RunStatus.RUNNING:
                break
            # A successful equivalent call is already authoritative for this
            # Run.  Models occasionally repeat a read-only request after a
            # valid result (most visibly for knowledge retrieval).  Reject it
            # at the single Runtime boundary instead of spending another tool
            # budget unit or producing duplicate side effects.  Explicit
            # retries remain possible after a failed/retryable result because
            # this guard only considers completed calls.
            if self._has_successful_equivalent_call(state.run_id, call):
                state = self._emit_pre_execution_rejection(
                    state,
                    call,
                    reason="an equivalent tool call already completed successfully",
                    error_code="duplicate_tool_call",
                )
                continue
            state = await self._execute_single_tool(
                state,
                call,
                started_at=started_at,
            )
            # A provider-level permanent failure is already represented in
            # the canonical tool-result message.  Do not execute sibling
            # calls from the same assistant turn after that boundary: a model
            # can emit several equivalent evidence calls in one response,
            # and continuing them would turn one outage into a retry storm.
            if self._last_non_retryable_tool_error(state.run_id, call.id):
                break
        return state

    def _last_non_retryable_tool_error(self, run_id: str, tool_call_id: str) -> bool:
        """Return whether this call ended with a non-retryable execution error."""

        for event in reversed(self.event_log.for_run(run_id)):
            if event.type != EventType.TOOL_CALL_FAILED:
                continue
            payload = event.payload
            if payload.get("tool_call_id") != tool_call_id:
                continue
            return payload.get("retryable") is False
        return False

    def _has_successful_equivalent_call(self, run_id: str, call: ToolCall) -> bool:
        """Return whether this exact tool request already completed.

        The EventLog is the source of truth, so the guard also works after a
        persisted Run is resumed.  Matching includes canonicalized arguments
        rather than only the tool name; a deliberate search with changed
        constraints is still a new call.
        """

        try:
            requested = json.dumps(call.arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError):
            requested = repr(call.arguments)
        events = self.event_log.for_run(run_id)
        requested_by_id: dict[str, tuple[str, str]] = {}
        completed_ids: dict[str, int] = {}
        for event in events:
            payload = event.payload
            if event.type == EventType.TOOL_CALL_REQUESTED:
                call_id = str(payload.get("tool_call_id") or "")
                if call_id:
                    try:
                        arguments = json.dumps(
                            payload.get("arguments") or {},
                            ensure_ascii=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        )
                    except (TypeError, ValueError):
                        arguments = repr(payload.get("arguments"))
                    requested_by_id[call_id] = (str(payload.get("tool_name") or ""), arguments)
            elif event.type == EventType.TOOL_CALL_COMPLETED:
                call_id = str(payload.get("tool_call_id") or "")
                if call_id:
                    completed_ids[call_id] = event.seq
        for call_id, (name, arguments) in requested_by_id.items():
            completed_seq = completed_ids.get(call_id)
            if completed_seq is None or name != call.name:
                continue
            # These read capabilities are single-shot within one unchanged
            # decision state.  A model changing only wording/top_k after a
            # successful lookup is still repeating the same semantic
            # operation.  A completed state-changing capability or an
            # explicit task/plan adaptation, however, creates a new state in
            # which refreshing recommendations/search is meaningful.
            if call.name in {
                "search_rental_knowledge",
                "recommend_rental_listings",
                "search_rental_listings",
                "review_rental_contract",
            }:
                if not self._has_meaningful_state_change(events, completed_seq):
                    return True
                continue
            if arguments != requested:
                continue
            # A state-changing capability between two identical reads can
            # legitimately make the same query meaningful again (for example
            # exclude a listing, then refresh recommendations).  Only suppress
            # an immediate equivalent repeat with no completed capability in
            # between.
            later_completion = any(
                event.type == EventType.TOOL_CALL_COMPLETED
                and event.seq > completed_seq
                and str(event.payload.get("tool_call_id") or "") != call_id
                for event in events
            )
            if not later_completion:
                return True
        return False

    @staticmethod
    def _has_meaningful_state_change(events, completed_seq: int) -> bool:
        """Whether the Run changed its decision state after a read completed."""

        for event in events:
            if event.seq <= completed_seq:
                continue
            if event.type in {
                EventType.TOOL_CALL_COMPLETED,
                EventType.TASK_ADAPTATION_APPLIED,
                EventType.PLAN_UPDATED,
            }:
                return True
        return False

    @staticmethod
    def _cancelled_tool_result(call: ToolCall, reason: str) -> ToolResult:
        return ToolResult(
            tool_call_id=call.id,
            tool_name=call.name,
            status="error",
            error=ToolError(
                code="cancelled",
                message=reason,
                retryable=False,
            ),
        )

    def _record_tool_result(self, state: RunState, result: ToolResult) -> RunState:
        if result.status == "success":
            state = self._emit(
                state,
                EventType.TOOL_CALL_COMPLETED,
                {
                    "tool_call_id": result.tool_call_id,
                    "tool_name": result.tool_name,
                    "duration_ms": result.duration_ms,
                },
            )
        elif result.status == "rejected":
            state = self._emit(
                state,
                EventType.TOOL_CALL_REJECTED,
                {
                    "tool_call_id": result.tool_call_id,
                    "tool_name": result.tool_name,
                    "reason": result.error.message if result.error else "rejected",
                    "error": result.error.code if result.error else "rejected",
                    "arguments_valid": bool(
                        result.error and result.error.code != "invalid_arguments"
                    ),
                    "executed": False,
                },
            )
        else:
            state = self._emit(
                state,
                EventType.TOOL_CALL_FAILED,
                {
                    "tool_call_id": result.tool_call_id,
                    "tool_name": result.tool_name,
                    "error": result.error.message if result.error else "tool failed",
                    "error_code": result.error.code if result.error else "permanent",
                    "retryable": result.retryable,
                    "duration_ms": result.duration_ms,
                },
            )

        message = Message.tool_result(
            tool_call_id=result.tool_call_id,
            name=result.tool_name,
            content=result.to_message_content(),
        )
        return self._emit(
            state,
            EventType.TOOL_RESULT_RECORDED,
            {"message": message.to_dict()},
        )

    def _emit_pre_execution_rejection(
        self,
        state: RunState,
        call: ToolCall,
        *,
        reason: str,
        error_code: str = "budget_exceeded",
    ) -> RunState:
        state = self._emit(
            state,
            EventType.TOOL_CALL_REJECTED,
            {
                "tool_call_id": call.id,
                "tool_name": call.name,
                "reason": reason,
                "error": error_code,
                "arguments_valid": True,
                "executed": False,
                "pre_execution": True,
            },
        )
        result = ToolResult(
            tool_call_id=call.id,
            tool_name=call.name,
            status="rejected",
            error=None,
        )
        message = Message.tool_result(
            tool_call_id=call.id,
            name=call.name,
            content={
                "status": "rejected",
                "error": {"code": error_code, "message": reason},
            },
        )
        return self._emit(
            state,
            EventType.TOOL_RESULT_RECORDED,
            {"message": message.to_dict()},
        )

    def _terminate_budget(self, state: RunState, reason: str) -> RunState:
        state = self._emit(
            state,
            EventType.BUDGET_EXCEEDED,
            {"reason": reason},
        )
        return self._emit(
            state,
            EventType.RUN_TERMINATED,
            {"reason": reason},
        )

    def _apply_model_plan_update(self, state: RunState, action: AgentAction):
        if action.plan_patch is None:
            raise PlanValidationError("update_plan requires plan_patch")
        raw = action.plan_patch.get("plan", action.plan_patch)
        if not isinstance(raw, dict):
            raise PlanValidationError("plan_patch must contain a plan object")
        plan = Plan.from_dict(raw)
        if state.plan is None:
            if plan.version != 1:
                raise PlanValidationError("the first plan version must be 1")
        elif plan.plan_id != state.plan.plan_id or plan.version <= state.plan.version:
            raise PlanValidationError("plan update must preserve ID and increase version")
        self.plan_validator.validate(plan, registry=self.registry)
        return self._emit(
            state,
            EventType.PLAN_UPDATED,
            {
                "plan": plan.to_dict(),
                "current_step_id": plan.current_step.step_id if plan.current_step else None,
                "reason": action.reason or "model plan update",
            },
        )

    def _ensure_agentic_task(
        self,
        state: RunState,
        *,
        requested_task_id: str | None,
    ) -> RunState:
        """Attach or create one task without starting a second execution loop."""

        if requested_task_id is not None:
            task = self.task_store.load(requested_task_id)
            if task is None:
                raise RunNotFoundError(f"agentic task {requested_task_id} was not found")
            if task.user_id != state.user_id or task.session_id != state.session_id:
                raise RunResumeError("task ownership does not match session/user")
            task = task.with_status(TaskStatus.ACTIVE).with_feedback(state.original_user_message)
            self.task_store.save(task)
            state = self._emit(
                state,
                EventType.AGENTIC_TASK_ATTACHED,
                {
                    "task_id": task.task_id,
                    "task_type": task.task_type,
                    "task_status": task.status.value,
                    "task_version": task.version,
                },
            )
            return self._emit(
                state,
                EventType.TASK_FEEDBACK_RECORDED,
                {
                    "task_id": task.task_id,
                    "task_status": task.status.value,
                    "task_version": task.version,
                    "feedback": state.original_user_message,
                },
            )

        if not self._should_start_agentic_task(state):
            return state
        spec = self.task_registry.resolve("rental_hunt")
        if spec is None:
            return state
        entities = self._task_entities_from_intents(state)
        task = spec.factory(
            task_id=None,
            user_id=state.user_id,
            session_id=state.session_id,
            goal=state.original_user_message,
            entities=entities,
            limits=None,
        )
        self.task_store.create(task)
        return self._emit(
            state,
            EventType.AGENTIC_TASK_STARTED,
            {
                "task_id": task.task_id,
                "task_type": task.task_type,
                "task_status": task.status.value,
                "task_version": task.version,
                "goal": task.goal,
            },
        )

    @staticmethod
    def _should_start_agentic_task(state: RunState) -> bool:
        text = state.original_user_message.lower()
        markers = (
            "帮我找房",
            "综合筛选",
            "租房方案",
            "多轮",
            "持续筛选",
            "调整条件",
            "找到合适",
        )
        return any(marker in text for marker in markers)

    @staticmethod
    def _task_entities_from_intents(state: RunState) -> dict[str, Any]:
        if state.intent_set is None:
            return {}
        for intent in state.intent_set.intents:
            if intent.type in {"search_listings", "recommend_listings"}:
                return dict(intent.entities)
        return {}

    def _task_state_for_run(self, state: RunState) -> TaskState | None:
        if state.task_id is None:
            return None
        task = self.task_store.load(state.task_id)
        if task is None:
            raise RunNotFoundError(f"agentic task {state.task_id} was not found")
        return task

    def _observe_task_after_tool(self, state: RunState, result: ToolResult) -> RunState:
        if state.task_id is None:
            return state
        task = self._task_state_for_run(state)
        assert task is not None
        spec = self.task_registry.resolve(task.task_type)
        if spec is None:
            return state
        observation = TaskObservation(
            capability_name=result.tool_name,
            status=result.status,
            output=_task_output_summary(result.output),
            tool_call_id=result.tool_call_id,
        )
        updated, evaluation = spec.workflow.observe(task, observation)
        self.task_store.save(updated)
        return self._emit(
            state,
            EventType.TASK_OBSERVATION_RECORDED,
            {
                "task_id": updated.task_id,
                "task_status": updated.status.value,
                "task_version": updated.version,
                "observation": observation.to_dict(),
                "workflow_options": [item.to_dict() for item in evaluation.options],
                "completion_ready": evaluation.completion_ready,
                "ask_user": evaluation.ask_user,
                "notes": list(evaluation.notes),
            },
        )

    def _apply_task_update(self, state: RunState, action: AgentAction) -> RunState:
        if state.task_id is None:
            raise ValueError("update_task requires an active Agentic Task")
        if action.task_patch is None:
            raise ValueError("update_task requires task_patch")
        task = self._task_state_for_run(state)
        assert task is not None
        spec = self.task_registry.resolve(task.task_type)
        if spec is None:
            raise ValueError(f"no task specification for {task.task_type}")
        patch = ConstraintPatch.from_dict(action.task_patch)
        updated = spec.workflow.apply_patch(
            task,
            patch,
            reason=action.reason or "model task adaptation",
        )
        if patch.feedback:
            updated = updated.with_feedback(patch.feedback)
        self.task_store.save(updated)
        return self._emit(
            state,
            EventType.TASK_ADAPTATION_APPLIED,
            {
                "task_id": updated.task_id,
                "task_status": updated.status.value,
                "task_version": updated.version,
                "patch": patch.to_dict(),
                "reason": action.reason or "model task adaptation",
                "accepted": True,
            },
        )

    def _mark_task_waiting(self, state: RunState, reason: str) -> RunState:
        if state.task_id is None:
            return state
        task = self._task_state_for_run(state)
        assert task is not None
        updated = task.with_status(TaskStatus.WAITING_USER)
        self.task_store.save(updated)
        return self._emit(
            state,
            EventType.AGENTIC_TASK_WAITING_USER,
            {
                "task_id": updated.task_id,
                "task_status": updated.status.value,
                "task_version": updated.version,
                "reason": reason,
            },
        )

    def _fail_task(self, state: RunState, *, reason: str) -> RunState:
        """Persist a terminal task failure before failing the current Run."""

        if state.task_id is None:
            return state
        task = self._task_state_for_run(state)
        assert task is not None
        if task.status != TaskStatus.FAILED:
            task = task.with_status(TaskStatus.FAILED)
            self.task_store.save(task)
        return self._emit(
            state,
            EventType.AGENTIC_TASK_FAILED,
            {
                "task_id": task.task_id,
                "task_status": task.status.value,
                "task_version": task.version,
                "reason": reason,
            },
        )

    def _complete_task(self, state: RunState) -> RunState:
        if state.task_id is None:
            return state
        task = self._task_state_for_run(state)
        assert task is not None
        updated = task.with_status(TaskStatus.COMPLETED)
        self.task_store.save(updated)
        return self._emit(
            state,
            EventType.AGENTIC_TASK_COMPLETED,
            {
                "task_id": updated.task_id,
                "task_status": updated.status.value,
                "task_version": updated.version,
            },
        )

    def _update_plan_step_for_tool(
        self,
        state,
        call: ToolCall,
        *,
        status: PlanStepStatus,
        reason: str,
    ):
        plan = state.plan
        if plan is None:
            return state
        step = plan.step_for_capability(call.name)
        if step is None or step.status == status:
            return state
        steps = [
            item.with_status(status) if item.step_id == step.step_id else item
            for item in plan.steps
        ]
        completed = {
            item.step_id
            for item in steps
            if item.status == PlanStepStatus.COMPLETED
        }
        steps = [
            item.with_status(PlanStepStatus.READY)
            if item.status == PlanStepStatus.PENDING
            and set(item.dependencies).issubset(completed)
            else item
            for item in steps
        ]
        updated = plan.with_steps(tuple(steps))
        self.plan_validator.validate(updated, registry=self.registry)
        current = updated.current_step
        return self._emit(
            state,
            EventType.PLAN_UPDATED,
            {
                "plan": updated.to_dict(),
                "current_step_id": current.step_id if current else None,
                "reason": reason,
            },
        )

    def _emit(self, state: RunState, event_type: str, payload: dict[str, Any]) -> RunState:
        event = self.event_log.append(
            run_id=state.run_id,
            session_id=state.session_id,
            event_type=event_type,
            payload=payload,
            seq=state.last_event_seq + 1,
        )
        next_state = self.reducer.apply(state, event)
        self._persist_state(next_state)
        return next_state

    def _persist_state(self, state: RunState) -> None:
        """Persist a derived snapshot and update the resumable-run index.

        Event append remains the source of truth.  A snapshot failure is
        intentionally non-fatal: a later restore can replay the Event Log from
        an older snapshot (or from the beginning).
        """

        try:
            self.snapshot_store.save(snapshot_for_state(state))
        except Exception as exc:  # noqa: BLE001 - snapshot is a rebuildable projection
            logger.warning("Runtime snapshot write failed for %s: %s", state.run_id, exc)

        if state.status == RunStatus.WAITING_USER:
            try:
                self.active_run_store.set_active_run(
                    user_id=state.user_id,
                    session_id=state.session_id,
                    run_id=state.run_id,
                )
            except Exception as exc:  # noqa: BLE001 - index is rebuildable
                logger.warning("Active Run index write failed for %s: %s", state.run_id, exc)
        elif state.status in {
            RunStatus.COMPLETED,
            RunStatus.FAILED,
            RunStatus.TERMINATED,
        }:
            try:
                self.active_run_store.clear_active_run(
                    user_id=state.user_id,
                    session_id=state.session_id,
                    run_id=state.run_id,
                )
            except Exception as exc:  # noqa: BLE001 - index is rebuildable
                logger.warning("Active Run index clear failed for %s: %s", state.run_id, exc)

    def _deadline_exceeded(self, state: RunState, started_at: float) -> bool:
        return self.clock() - started_at >= state.limits.run_timeout_seconds


    @staticmethod
    def _assistant_message(action: AgentAction) -> Message:
        if action.type == ActionType.CALL_CAPABILITY:
            return Message.assistant(tool_calls=action.tool_calls)
        if action.type == ActionType.ASK_USER:
            return Message.assistant(content=action.question or "")
        if action.type == ActionType.STOP:
            return Message.assistant(content=action.reason or "")
        if action.type == ActionType.UPDATE_PLAN:
            return Message.assistant(content=action.reason or "plan updated")
        if action.type == ActionType.UPDATE_TASK:
            return Message.assistant(content=action.reason or "task updated")
        return Message.assistant(content=action.content or "")

    @staticmethod
    def _validate_action(action: AgentAction) -> None:
        if not isinstance(action, AgentAction):
            raise ModelProtocolError("model response is not an AgentAction")
        if action.type == ActionType.FINAL_ANSWER and action.content is None:
            raise ModelProtocolError("final_answer requires content")
        if action.type == ActionType.CALL_CAPABILITY:
            if not action.tool_calls:
                raise ModelProtocolError(
                    "call_capability requires at least one tool call"
                )
            ids = [call.id for call in action.tool_calls]
            if not all(ids) or len(ids) != len(set(ids)):
                raise ModelProtocolError("tool calls require unique non-empty IDs")
        if action.type == ActionType.ASK_USER and not action.question:
            raise ModelProtocolError("ask_user requires a question")
        if action.type == ActionType.STOP and not action.reason:
            raise ModelProtocolError("stop requires a reason")
        if action.type == ActionType.UPDATE_PLAN and not action.plan_patch:
            raise ModelProtocolError("update_plan requires plan_patch")
        if action.type == ActionType.UPDATE_TASK and not action.task_patch:
            raise ModelProtocolError("update_task requires task_patch")


def _limits_to_dict(limits: RunLimits) -> dict[str, object]:
    return {
        "max_iterations": limits.max_iterations,
        "max_tool_calls": limits.max_tool_calls,
        "max_failed_tool_calls": limits.max_failed_tool_calls,
        "max_retries_per_tool": limits.max_retries_per_tool,
        "run_timeout_seconds": limits.run_timeout_seconds,
        "default_tool_timeout_seconds": limits.default_tool_timeout_seconds,
    }


def _task_output_summary(output: Any) -> dict[str, Any]:
    """Keep task projections small and avoid persisting arbitrary tool payloads."""

    if not isinstance(output, dict):
        return {"value": str(output)[:500]}
    summary: dict[str, Any] = {}
    for key in (
        "total_matches",
        "candidate_count",
        "recommendation_count",
        "recommendations",
        "listings",
        "applied_filters",
        "query",
        "data_disclaimer",
    ):
        value = output.get(key)
        if key in {"listings", "recommendations"} and isinstance(value, list):
            summary[key] = value[:10]
        elif isinstance(value, (str, int, float, bool, dict, list)):
            summary[key] = value
    return summary

