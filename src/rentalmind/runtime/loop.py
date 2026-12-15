"""Durable execution loop for native tool calls."""

from __future__ import annotations

import asyncio
import hashlib
from functools import partial
import json
import time
from collections import defaultdict
from collections.abc import AsyncIterator, Iterable
from dataclasses import asdict, replace

from ..capabilities.registry import CapabilityRegistry
from ..context.assembler import ContextAssembler
from ..context.compaction_models import RunContextCompactionState
from ..context.compactor import RunContextCompactor
from ..context.provider import ContextProvider
from ..llm.protocol import LLMClient, model_activity, respond_with_activity
from ..memory.contracts import MemoryReader, MemoryWriter
from ..privacy import redact_pii
from ..memory.models import MemoryQuery, MemoryWriteRequest, WorkingTurn
from ..tools.executor import ToolExecutor
from ..tools.spec import ToolError, ToolResult
from .errors import RunResumeError
from .events import Event, EventLog, EventType
from .framework_tools import FrameworkResult, register_framework_tools
from .messages import Message, MessageContent, ToolCall, message_text, safe_content
from .persistence.contracts import DurableEventLog, RunLock
from .persistence.in_memory import InMemoryActiveRunStore, InMemoryRunLock, InMemorySnapshotStore
from .persistence.recovery import RunRecovery
from .policy import ToolPolicy
from .reducer import StateReducer
from .state import RunLimits, RunResult, RunState, RunStatus, pending_calls


class Runtime:
    def __init__(
        self,
        *,
        llm: LLMClient,
        registry: CapabilityRegistry,
        event_log: DurableEventLog | None = None,
        policy: ToolPolicy | None = None,
        context_providers: Iterable[ContextProvider] | None = None,
        context_token_budget: int | None = None,
        context_compactor: RunContextCompactor | None = None,
        system_prompt: str | None = None,
        memory_reader: MemoryReader | None = None,
        memory_writer: MemoryWriter | None = None,
        snapshot_store=None,
        active_run_store=None,
        run_lock: RunLock | None = None,
        clock=time.monotonic,
        purpose: str = "agent_turn",
        prepare_context=None,
    ) -> None:
        self.llm = llm
        self.registry = registry
        if purpose != "subagent":
            register_framework_tools(self.registry)
        self.event_log = event_log if event_log is not None else EventLog()
        self.reducer = StateReducer()
        self.snapshot_store = snapshot_store if snapshot_store is not None else InMemorySnapshotStore()
        self.active_run_store = active_run_store if active_run_store is not None else InMemoryActiveRunStore()
        self.run_lock = run_lock if run_lock is not None else InMemoryRunLock()
        self.recovery = RunRecovery(
            self.event_log, self.snapshot_store, self.active_run_store, self.run_lock, self.reducer,
        )
        self.tool_executor = ToolExecutor(self.registry, policy=policy)
        self.context_assembler = ContextAssembler(
            registry=self.registry, providers=context_providers,
            token_budget=context_token_budget, system_prompt=system_prompt,
        )
        self.context_compactor = context_compactor
        self.memory_reader = memory_reader
        self.memory_writer = memory_writer
        self.clock = clock
        self.purpose = purpose
        self.prepare_context = prepare_context
        self._subscriptions: dict[str, set[asyncio.Queue]] = defaultdict(set)

    async def run(
        self, *, user_message: MessageContent, session_id: str = "default",
        user_id: str = "anonymous", limits: RunLimits | None = None, run_id: str | None = None,
    ) -> RunResult:
        state = RunState.create(user_message=message_text(user_message), session_id=session_id,
                                user_id=user_id, limits=limits)
        if run_id is not None:
            state = replace(state, run_id=run_id)
        async with self.recovery.lease(state.run_id):
            state = self._emit(state, EventType.RUN_CREATED, {
                "user_id": user_id, "original_user_message": state.original_user_message,
                "limits": asdict(state.limits),
            })
            state = self._emit(state, EventType.RUN_STARTED, {})
            return await self._advance(state, user_message)

    async def resume(
        self, *, run_id: str, user_message: MessageContent, session_id: str, user_id: str,
    ) -> RunResult:
        if not user_message or isinstance(user_message, str) and not user_message.strip():
            raise RunResumeError("resume message must not be empty")
        async with self.recovery.lease(run_id):
            state = self.recovery.restore(run_id)
            self._check_owner(state, user_id, session_id)
            if state.status != RunStatus.WAITING_USER:
                raise RunResumeError(f"run {run_id} is not resumable from {state.status.value}")
            state = self._emit(state, EventType.RUN_RESUMED, {})
            return await self._advance(state, user_message)

    def inspect(self, *, run_id: str, user_id=None, session_id=None) -> RunResult:
        state = self.recovery.restore(run_id)
        self._check_owner(state, user_id, session_id)
        return RunResult.from_state(state)

    @staticmethod
    def _check_owner(state, user_id, session_id):
        if ((user_id is not None and user_id != state.user_id)
                or (session_id is not None and session_id != state.session_id)):
            raise RunResumeError("run ownership does not match session/user")

    def recover_orphaned_runs(self) -> int:
        return self.recovery.recover(self._close_calls, self._emit)

    async def subscribe(self, run_id: str) -> AsyncIterator[Event]:
        queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=64)
        subscribers = self._subscriptions[run_id]
        subscribers.add(queue)
        try:
            while True:
                yield await queue.get()
        finally:
            subscribers.discard(queue)
            if not subscribers:
                self._subscriptions.pop(run_id, None)

    def _emit(self, state: RunState, event_type: str, payload: dict) -> RunState:
        payload = safe_content(payload)
        seq = state.last_event_seq + 1
        # Validate the transition before touching the durable event stream.
        candidate = Event("", state.run_id, state.session_id, seq, event_type, payload)
        next_state = self.reducer.apply(state, candidate)
        event = self.event_log.append(
            run_id=state.run_id, session_id=state.session_id,
            event_type=event_type, payload=payload, seq=seq,
        )
        self.recovery.persist(next_state)
        for queue in self._subscriptions.get(state.run_id, ()):
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(replace(event, payload=safe_content(event.payload)))
        return next_state

    async def _advance(self, state: RunState, user_content: MessageContent) -> RunResult:
        if self.purpose == "subagent":
            return await self._advance_turns(state, user_content)
        token = model_activity.set([])
        try:
            return await self._advance_turns(state, user_content)
        finally:
            model_activity.reset(token)

    def _record_auxiliary(self, state):
        entries = model_activity.get()
        if entries and self.purpose != "subagent":
            for entry in entries:
                state = self._emit(state, EventType.MODEL_CALL_COMPLETED, entry)
            entries.clear()
        return state

    async def _advance_turns(self, state, user_content):
        start = self.clock()
        deadline = start + max(0, state.limits.run_timeout_seconds - state.elapsed_seconds)
        state = self._emit(state, EventType.USER_MESSAGE_APPENDED, {
            "message": Message.user(user_content).to_dict(),
        })
        # Keep the live attachment available only during this request.
        live_message = Message.user(user_content)
        durable_message = state.messages[-1]
        try:
            async with asyncio.timeout(max(0, deadline - self.clock())):
                state = await self._turns(state, live_message, durable_message, start, deadline)
        except (TimeoutError, asyncio.CancelledError) as exc:
            if exc.args == ("Run lease lost",):
                raise
            state = self.recovery.restore(state.run_id)
            if state.status == RunStatus.RUNNING:
                reason = "run cancelled" if isinstance(exc, asyncio.CancelledError) else "run deadline exceeded"
                state = await self._shielded(self._interrupt(state, reason))
        except Exception as exc:
            state = self.recovery.restore(state.run_id)
            if state.status != RunStatus.RUNNING:
                raise
            state = self._close_calls(state, "run failed")
            state = self._emit(state, EventType.RUN_FAILED, {"error": type(exc).__name__})
        state = await self._shielded(self._write_memory(state))
        return RunResult.from_state(self._record_auxiliary(state))

    @staticmethod
    async def _shielded(coro):
        task = asyncio.create_task(coro)
        while True:
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError as exc:
                if task.cancelled() or exc.args == ("Run lease lost",):
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                    raise

    async def _interrupt(self, state, reason):
        if reason == "run deadline exceeded":
            state = self._emit(state, EventType.BUDGET_EXCEEDED, {"reason": reason})
        state = self._close_calls(state, reason)
        return self._emit(state, EventType.RUN_TERMINATED, {"reason": reason})

    async def _turns(self, state, live_message, durable_message, start, deadline):
        if self.prepare_context is not None:
            await self.prepare_context(state.user_id, state.session_id)
        state, memory = await self._read_memory(state)
        respond = partial(respond_with_activity, self.llm) if self.purpose == "subagent" else self.llm.respond
        while state.status == RunStatus.RUNNING:
            if state.iteration_count >= state.limits.max_iterations:
                return self._budget(state, "maximum model iterations exceeded")
            if self.clock() >= deadline:
                return self._budget(state, "run deadline exceeded")
            state, context = await self._build_context(state, memory, live_message, durable_message)
            compactor = self.context_compactor
            if compactor and context.estimated_tokens > compactor.budget.usable_tokens:
                state = self._emit(state, EventType.CONTEXT_BUDGET_EXCEEDED, {
                    "estimated_tokens": context.estimated_tokens,
                    "usable_tokens": compactor.budget.usable_tokens,
                })
                return self._budget(state, "context budget exceeded after compaction")
            names = [schema["name"] for schema in context.tool_schemas]
            state = self._emit(state, EventType.CONTEXT_SNAPSHOT_CREATED, {
                "provider_names": list(context.provider_names),
                "omitted_providers": list(context.omitted_providers),
                "estimated_tokens": context.estimated_tokens, "token_budget": context.token_budget,
            })
            state = self._emit(state, EventType.CAPABILITY_CANDIDATES_RESOLVED, {"candidate_names": names})
            state = self._emit(state, EventType.MODEL_TURN_STARTED, {
                "iteration": state.iteration_count + 1, "available_tool_names": names,
                "message_count": len(context.messages), "purpose": self.purpose,
            })
            try:
                started = self.clock()
                response = await respond(
                    messages=context.messages, context=context, purpose=self.purpose,
                )
                message = response.message
                ids = [call.id for call in message.tool_calls]
                prior = {call.id for item in state.messages for call in item.tool_calls}
                if (message.role != "assistant" or len(set(ids)) != len(ids)
                        or any(not call_id or call_id in prior for call_id in ids)
                        or any(not call.name for call in message.tool_calls)
                        or not (ids or message_text(message.content).strip())):
                    raise ValueError("Invalid assistant response")
            except Exception as exc:
                error = str(exc) if not isinstance(live_message.content, list) else type(exc).__name__
                state = self._emit(state, EventType.MODEL_PROTOCOL_ERROR, {"error": error})
                return self._emit(state, EventType.RUN_FAILED, {"error": error})
            if self.purpose != "subagent":
                state = self._emit(state, EventType.MODEL_CALL_COMPLETED, {
                    "iteration": state.iteration_count, "finish_reason": response.finish_reason,
                    "usage": asdict(response.usage) if response.usage else None,
                    "provider_metadata": response.provider_metadata, "purpose": self.purpose,
                    "duration_ms": (self.clock() - started) * 1000,
                })
            if not ids:
                message = replace(message, content=redact_pii(message.content))
            state = self._emit(state, EventType.ASSISTANT_RESPONSE_RECORDED, {"message": message.to_dict()})
            if not ids:
                return self._emit(state, EventType.RUN_COMPLETED, {
                    "final_message": message_text(message.content),
                })
            for call in message.tool_calls:
                if state.tool_call_count >= state.limits.max_tool_calls:
                    return self._budget(state, "maximum tool calls exceeded")
                if self.clock() >= deadline:
                    return self._budget(state, "run deadline exceeded")
                if state.failed_tool_call_count >= max(1, state.limits.max_failed_tool_calls):
                    return self._budget(state, "maximum failed tool calls exceeded")
                state, question = await self._call_tool(state, call, deadline)
                if question is not None:
                    state = self._close_calls(state, "awaiting user input")
                    return self._emit(state, EventType.RUN_WAITING_FOR_USER, {
                        "reason": question, "elapsed_seconds": state.elapsed_seconds + self.clock() - start,
                    })
        return state

    async def _build_context(self, state, memory, live_message, durable_message):
        compactor = self.context_compactor
        def assemble(messages=None, *, apply_budget=True, current_state=state):
            return self.context_assembler.build(
                current_state, memory_result=memory, preserve_transcript=compactor is not None,
                transcript_messages=messages, apply_budget=apply_budget,
            )

        if compactor:
            previous = state.context_compaction or RunContextCompactionState()
            effective = compactor.project(state, previous)
            measured = assemble(effective, apply_budget=False)
            if compactor.should_compact(state=state, context=measured, compaction_state=previous):
                state = self._emit(state, EventType.CONTEXT_COMPACTION_STARTED, {
                    "iteration": state.iteration_count + 1, "before_estimated_tokens": measured.estimated_tokens,
                })
                projection, updated = await compactor.compact(
                    state=state, context=measured, compaction_state=previous,
                )
            elif measured.estimated_tokens > compactor.budget.hard_limit_tokens:
                projection, updated = compactor.narrow(state=state, context=measured, compaction_state=previous)
            else:
                projection, updated = None, previous
            if projection and (updated != previous or projection.fallback_used):
                kind = (EventType.CONTEXT_COMPACTION_FAILED if projection.fallback_used
                        else EventType.CONTEXT_COMPACTION_COMPLETED)
                state = self._emit(state, kind, {
                    "iteration": state.iteration_count + 1, "compaction_state": updated.to_dict(),
                    "fallback_used": projection.fallback_used,
                    "dropped_message_count": projection.dropped_message_count,
                    "after_estimated_tokens": projection.estimated_tokens,
                    "summary_version": updated.summary_version,
                    **({"error_type": projection.metadata["error"]} if "error" in projection.metadata else {}),
                    "covered_event_seq": updated.covered_event_seq,
                })
            context = assemble(projection.messages if projection else effective, current_state=state)
        else:
            context = assemble()
        if isinstance(live_message.content, list):
            messages = list(context.messages)
            for index in range(len(messages) - 1, -1, -1):
                if messages[index] is durable_message:
                    messages[index] = live_message
                    break
            else:
                if any(isinstance(block, dict) and block.get("type") == "image"
                       for block in live_message.content):
                    messages.append(live_message)
            context = replace(context, messages=tuple(messages))
        remaining = state.limits.max_tool_calls - state.tool_call_count
        if remaining in (1, 2):
            hint = Message.user(
                f"Runtime budget reference: {remaining} tool call(s) remaining in this run. "
                "Answer with existing evidence if sufficient; otherwise check only the key missing evidence."
            )
            index = next((i for i, item in enumerate(context.messages) if item.role != "system"),
                         len(context.messages))
            context = replace(context, messages=(*context.messages[:index], hint, *context.messages[index:]),
                              estimated_tokens=context.estimated_tokens + (len(str(hint.to_dict())) + 3) // 4)
        return self._record_auxiliary(state), context

    async def _call_tool(self, state, call, deadline):
        spec = self.registry.resolve(call.name)
        state = self._emit(state, EventType.CAPABILITY_SELECTION_RECORDED, {
            "name": call.name, "version": spec.version if spec else None, "resolved": spec is not None,
        })
        fingerprint = _fingerprint(call)
        retries = state.retry_count_for(call.name)
        if fingerprint is None:
            return self._reject(state, call, "invalid_arguments", "Arguments must be canonical JSON"), None
        if fingerprint in state.successful_calls:
            return self._reject(state, call, "duplicate_tool_call", "Equivalent tool call already succeeded"), None
        if spec is not None and not spec.enabled:
            return self._reject(state, call, "unavailable", "Tool is disabled"), None
        if retries > state.limits.max_retries_per_tool:
            return self._reject(state, call, "retry_budget_exceeded", "Tool retry budget exhausted"), None
        prepared, rejected = await self.tool_executor.prepare(
            run_id=state.run_id, call=call, user_id=state.user_id, session_id=state.session_id,
        )
        if rejected:
            return self._record_result(state, rejected, pre_execution=True), None
        if retries:
            state = self._emit(state, EventType.RETRY_SCHEDULED, {
                "tool_name": call.name, "retry_number": retries,
            })
        payload = {"tool_call_id": call.id, "tool_name": call.name}
        state = self._emit(state, EventType.TOOL_CALL_REQUESTED, {**payload, "arguments": call.arguments})
        state = self._emit(state, EventType.TOOL_CALL_STARTED, payload)
        result = await self.tool_executor.execute_prepared(prepared, timeout_seconds=min(
            prepared.spec.timeout_seconds if prepared.spec.use_declared_timeout
            else min(state.limits.default_tool_timeout_seconds, prepared.spec.timeout_seconds),
            max(0, deadline - self.clock()),
        ))
        effect = result.output if isinstance(result.output, FrameworkResult) else None
        if effect is not None:
            result = replace(result, output=effect.output)
            if effect.plan is not None:
                state = self._emit(state, EventType.PLAN_UPDATED, {"steps": effect.plan})
        state = self._record_result(
            state, result, fingerprint=fingerprint,
            state_changed=effect is None and prepared.spec.side_effect == "write",
        )
        return state, effect.question if effect else None

    def _record_result(self, state, result, *, fingerprint=None, state_changed=False, pre_execution=False):
        kind = {"success": EventType.TOOL_CALL_COMPLETED, "rejected": EventType.TOOL_CALL_REJECTED}.get(
            result.status, EventType.TOOL_CALL_FAILED,
        )
        error = result.error
        payload = {
            "tool_call_id": result.tool_call_id, "tool_name": result.tool_name,
            "duration_ms": result.duration_ms, "retryable": result.retryable,
        }
        if error:
            payload.update(error=error.code if pre_execution else error.message, error_code=error.code,
                           reason=error.message, arguments_valid=error.code != "invalid_arguments")
        if pre_execution:
            payload.update(pre_execution=True, executed=False)
        payload["result"] = result.to_message_content()
        if kind == EventType.TOOL_CALL_COMPLETED:
            payload.update(fingerprint=fingerprint, state_changed=state_changed)
        state = self._emit(state, kind, payload)
        message = Message.tool_result(tool_call_id=result.tool_call_id, name=result.tool_name,
                                      content=result.to_message_content())
        return self._emit(self._record_auxiliary(state), EventType.TOOL_RESULT_RECORDED, {"message": message.to_dict()})

    def _reject(self, state, call, code, reason):
        result = ToolResult(call.id, call.name, "rejected", error=ToolError(code, reason))
        return self._record_result(state, result, pre_execution=True)

    def _close_calls(self, state, reason):
        settled = {event.payload.get("tool_call_id"): event.payload.get("result")
                   for event in self.event_log.for_run(state.run_id)
                   if event.type in {EventType.TOOL_CALL_COMPLETED, EventType.TOOL_CALL_FAILED,
                                     EventType.TOOL_CALL_REJECTED}}
        for call in pending_calls(state):
            result = ToolResult(call.id, call.name, "error", error=ToolError("cancelled", reason))
            if call.id in settled:
                message = Message.tool_result(tool_call_id=call.id, name=call.name,
                                              content=settled[call.id] or result.to_message_content())
                state = self._emit(state, EventType.TOOL_RESULT_RECORDED, {"message": message.to_dict()})
            elif call.id in state.active_tool_call_ids:
                state = self._record_result(state, result)
            else:
                state = self._reject(state, call, "cancelled", reason)
        return state

    def _budget(self, state, reason):
        state = self._emit(state, EventType.BUDGET_EXCEEDED, {"reason": reason})
        state = self._close_calls(state, reason)
        return self._emit(state, EventType.RUN_TERMINATED, {"reason": reason})

    async def _read_memory(self, state):
        if self.memory_reader is None:
            return state, None
        try:
            result = await self.memory_reader.read(MemoryQuery(
                user_id=state.user_id, session_id=state.session_id,
                query_text=message_text(state.messages[-1].content),
            ))
        except Exception as exc:
            return self._emit(state, EventType.MEMORY_READ_FAILED, {
                "error_type": type(exc).__name__, "retryable": True,
            }), None
        return self._emit(state, EventType.MEMORY_READ_COMPLETED, result.to_dict()), result

    async def _write_memory(self, state):
        if self.memory_writer is None:
            return state
        turns = []
        prior = 0
        for event in self.event_log.for_run(state.run_id):
            if event.type in {EventType.MEMORY_WRITE_COMPLETED, EventType.MEMORY_WRITE_FAILED}:
                if event.payload.get("layer_status", {}).get("working") == "ok":
                    prior = len(turns)
                continue
            if event.type not in {EventType.USER_MESSAGE_APPENDED, EventType.ASSISTANT_RESPONSE_RECORDED,
                                  EventType.TOOL_RESULT_RECORDED}:
                continue
            message = Message.from_dict(event.payload["message"])
            turns.append(WorkingTurn(
                role=message.role, content=message.content, source_event_id=event.event_id,
                metadata={key: value for key, value in {
                    "tool_call_id": message.tool_call_id, "name": message.name, "event_seq": event.seq,
                }.items() if value is not None},
            ))
        request = MemoryWriteRequest(
            user_id=state.user_id, session_id=state.session_id, turns=tuple(turns),
            source_event_ids=tuple(turn.source_event_id for turn in turns),
            run_status=state.status.value, allow_durable_extraction=state.status == RunStatus.COMPLETED,
            covered_event_seq=state.last_event_seq, working_offset=prior,
        )
        try:
            result = await self.memory_writer.write(request)
        except Exception as exc:
            return self._emit(state, EventType.MEMORY_WRITE_FAILED, {
                "error_type": type(exc).__name__, "retryable": True,
            })
        kind = (EventType.MEMORY_WRITE_COMPLETED if result.overall_status in {"ok", "skipped"}
                else EventType.MEMORY_WRITE_FAILED)
        state = self._emit(self._record_auxiliary(state), kind, result.to_dict())
        for layer, event_type in (
            ("summary", EventType.MEMORY_SUMMARY_UPDATED), ("profile", EventType.MEMORY_PROFILE_UPDATED),
            ("episodic", EventType.MEMORY_EPISODIC_RECORDED),
        ):
            if result.written_counts.get(layer) and result.layer_status.get(layer) == "ok":
                state = self._emit(state, event_type, result.details.get(layer, {}))
        return state


def _fingerprint(call: ToolCall) -> str | None:
    try:
        payload = json.dumps([call.name, call.arguments], sort_keys=True, allow_nan=False,
                             separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(payload.encode()).hexdigest()
