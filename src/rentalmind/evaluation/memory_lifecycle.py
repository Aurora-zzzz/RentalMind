"""End-to-end S15 memory lifecycle evaluation.

The evaluator deliberately goes through the public Runtime boundary.  It does
not call a memory store directly to manufacture a passing result: one run
writes memory, a later run reads it, and the Fake LLM receives the resulting
context.  The default ``unit`` mode uses provider-neutral in-memory stores;
``remote`` uses the application's configured Redis/Chroma adapters.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Mapping

from ..app import build_application
from ..llm.fake import ScriptedFakeLLM
from ..memory.config import MemoryConfig
from ..memory.models import (
    EpisodicEvent,
    MemoryQuery,
    MemoryQueryPlan,
    MemoryReadResult,
    MemoryStatus,
    ProfileDocument,
    SessionSummary,
    WorkingTurn,
)
from ..memory.policy import DefaultMemoryQueryPolicy
from ..memory.reader import DefaultMemoryReader
from ..memory.repository import MemoryStores
from ..memory.writer import DefaultMemoryWriter
from ..runtime.actions import AgentAction
from ..runtime.events import EventType
from ..runtime.messages import Message, ToolCall
from ..runtime.state import RunResult
from .models import CheckResult, ScenarioResult


class InMemoryLifecycleStores:
    """Small scoped store graph for a deterministic memory integration test."""

    def __init__(self) -> None:
        self.working: dict[tuple[str, str], list[WorkingTurn]] = {}
        self.summaries: dict[tuple[str, str], SessionSummary] = {}
        self.profiles: dict[str, ProfileDocument] = {}
        self.episodic: dict[str, EpisodicEvent] = {}

    async def append(self, *, user_id: str, session_id: str, turn: WorkingTurn) -> None:
        self.working.setdefault((user_id, session_id), []).append(turn)

    async def read_recent(self, *, user_id: str, session_id: str, limit: int) -> tuple[WorkingTurn, ...]:
        return tuple(self.working.get((user_id, session_id), ())[-limit:]) if limit else ()

    async def trim(self, *, user_id: str, session_id: str, keep: int) -> None:
        values = self.working.get((user_id, session_id), [])
        self.working[(user_id, session_id)] = values[-keep:] if keep else []

    async def delete_working(self, *, user_id: str, session_id: str) -> None:
        self.working.pop((user_id, session_id), None)

    async def delete_working_user(self, *, user_id: str) -> None:
        self.working = {
            key: value for key, value in self.working.items() if key[0] != user_id
        }

    async def get_summary(self, *, user_id: str, session_id: str) -> SessionSummary | None:
        return self.summaries.get((user_id, session_id))

    async def upsert_summary(self, *, user_id: str, summary: SessionSummary) -> None:
        key = (user_id, summary.session_id)
        current = self.summaries.get(key)
        if current is None or summary.version > current.version:
            self.summaries[key] = summary

    async def delete_summary(self, *, user_id: str, session_id: str) -> None:
        self.summaries.pop((user_id, session_id), None)

    async def delete_summary_user(self, *, user_id: str) -> None:
        self.summaries = {
            key: value for key, value in self.summaries.items() if key[0] != user_id
        }

    async def get_profile(self, *, user_id: str) -> ProfileDocument | None:
        return self.profiles.get(user_id)

    async def upsert_profile(self, profile: ProfileDocument) -> None:
        current = self.profiles.get(profile.user_id)
        if current is None or profile.version > current.version:
            self.profiles[profile.user_id] = profile

    async def delete_profile(self, *, user_id: str) -> None:
        self.profiles.pop(user_id, None)

    async def add_episodic(self, event: EpisodicEvent) -> None:
        self.episodic.setdefault(event.event_id, event)

    async def delete_episodic_user(self, *, user_id: str) -> None:
        self.episodic = {
            key: value
            for key, value in self.episodic.items()
            if value.user_id != user_id
        }

    async def query_episodic(
        self,
        plan: MemoryQueryPlan,
        query: MemoryQuery,
    ) -> tuple[EpisodicEvent, ...]:
        del query
        values = [item for item in self.episodic.values() if item.user_id == plan.user_id]
        if plan.episodic_scope.value == "session":
            values = [item for item in values if item.session_id == plan.session_id]
        elif plan.episodic_scope.value != "user":
            return ()
        for key, expected in plan.filters.items():
            values = [item for item in values if str(getattr(item, key, item.payload.get(key, ""))) == expected]
        return tuple(values[-plan.max_episodic_items :]) if plan.max_episodic_items else ()

    def as_stores(self) -> MemoryStores:
        return MemoryStores(
            working=_WorkingAdapter(self),
            summary=_SummaryAdapter(self),
            profile=_ProfileAdapter(self),
            episodic=_EpisodicAdapter(self),
        )


class _WorkingAdapter:
    def __init__(self, owner: InMemoryLifecycleStores) -> None:
        self.owner = owner

    async def append(self, **kwargs: Any) -> None:
        await self.owner.append(**kwargs)

    async def read_recent(self, **kwargs: Any) -> tuple[WorkingTurn, ...]:
        return await self.owner.read_recent(**kwargs)

    async def trim(self, **kwargs: Any) -> None:
        await self.owner.trim(**kwargs)

    async def delete(self, **kwargs: Any) -> None:
        await self.owner.delete_working(**kwargs)

    async def delete_user(self, **kwargs: Any) -> None:
        await self.owner.delete_working_user(**kwargs)


class _SummaryAdapter:
    def __init__(self, owner: InMemoryLifecycleStores) -> None:
        self.owner = owner

    async def get(self, **kwargs: Any) -> SessionSummary | None:
        return await self.owner.get_summary(**kwargs)

    async def upsert(self, **kwargs: Any) -> None:
        await self.owner.upsert_summary(**kwargs)

    async def delete(self, **kwargs: Any) -> None:
        await self.owner.delete_summary(**kwargs)

    async def delete_user(self, **kwargs: Any) -> None:
        await self.owner.delete_summary_user(**kwargs)


class _ProfileAdapter:
    def __init__(self, owner: InMemoryLifecycleStores) -> None:
        self.owner = owner

    async def get(self, **kwargs: Any) -> ProfileDocument | None:
        return await self.owner.get_profile(**kwargs)

    async def upsert(self, profile: ProfileDocument) -> None:
        await self.owner.upsert_profile(profile)

    async def delete(self, **kwargs: Any) -> None:
        await self.owner.delete_profile(**kwargs)


class _EpisodicAdapter:
    def __init__(self, owner: InMemoryLifecycleStores) -> None:
        self.owner = owner

    async def add(self, event: EpisodicEvent) -> None:
        await self.owner.add_episodic(event)

    async def query(self, plan: MemoryQueryPlan, query: MemoryQuery) -> tuple[EpisodicEvent, ...]:
        return await self.owner.query_episodic(plan, query)

    async def delete_user(self, **kwargs: Any) -> None:
        await self.owner.delete_episodic_user(**kwargs)


@dataclass(frozen=True, slots=True)
class _RunEvidence:
    result: RunResult
    events: tuple[Any, ...]
    model_messages: tuple[Message, ...]


def _action_responder(messages: tuple[Message, ...], _context: Any, _index: int) -> AgentAction:
    """Use the current request shape to select one deterministic action."""

    user_text = next(
        (str(message.content) for message in reversed(messages) if message.role == "user"),
        "",
    )
    tool_messages = [message for message in messages if message.role == "tool"]
    if "推荐房源" in user_text and not tool_messages:
        return AgentAction.call_capability(
            ToolCall(
                id="s15-recommend",
                name="recommend_rental_listings",
                arguments={"budget_max": 6000, "rent_type": "whole", "recommendation_limit": 3},
            )
        )
    if "排除" in user_text and not tool_messages:
        return AgentAction.call_capability(
            ToolCall(
                id="s15-decision",
                name="save_rental_listing_decision",
                arguments={"listing_ref": "B", "action": "exclude", "reason": "离地铁太远"},
            )
        )
    if "为什么" in user_text or "为何" in user_text:
        system_text = "\n".join(
            str(message.content) for message in messages if message.role == "system"
        )
        if "离地铁太远" in system_text and '"user_id": "eval-s15"' in system_text:
            return AgentAction.final_answer("根据历史记忆，之前排除 B 的原因是离地铁太远。")
        return AgentAction.final_answer("当前用户没有可用的该历史决策记录。")
    if tool_messages:
        return AgentAction.final_answer("已记录房源决策。")
    return AgentAction.final_answer("评估运行完成。")


async def _run_once(assembly: Any, llm: ScriptedFakeLLM, *, message: str, user_id: str, session_id: str) -> _RunEvidence:
    before = len(llm.calls)
    result = await assembly.runtime.run(
        user_message=message,
        user_id=user_id,
        session_id=session_id,
    )
    events = assembly.runtime.event_log.for_run(result.run_id)
    messages: list[Message] = []
    for call in llm.calls[before:]:
        messages.extend(call.messages)
    return _RunEvidence(result=result, events=events, model_messages=tuple(messages))


def _event_names(evidence: _RunEvidence) -> set[str]:
    return {event.type for event in evidence.events}


def _check(name: str, passed: bool, detail: str) -> CheckResult:
    return CheckResult(name=name, passed=passed, detail=detail)


async def run_memory_lifecycle(
    *,
    mode: str = "unit",
    dotenv_path: str | None = None,
    environment: Mapping[str, str] | None = None,
) -> ScenarioResult:
    """Run S15 using either isolated in-memory stores or remote adapters."""

    if mode not in {"unit", "remote"}:
        raise ValueError("memory lifecycle mode must be 'unit' or 'remote'")
    started = time.perf_counter()
    stores = InMemoryLifecycleStores() if mode == "unit" else None
    llm = ScriptedFakeLLM(responder=_action_responder)
    try:
        if stores is not None:
            config = MemoryConfig(
                working_max_items=20,
                working_compaction_threshold=20,
                working_keep_after_compaction=3,
            )
            memory_stores = stores.as_stores()
            reader = DefaultMemoryReader(
                memory_stores,
                policy=DefaultMemoryQueryPolicy(config),
                config=config,
            )
            writer = DefaultMemoryWriter(memory_stores, config=config)
            assembly = build_application(
                llm=llm,
                memory_mode="none",
                memory_reader=reader,
                memory_writer=writer,
                dotenv_path=dotenv_path,
                environment=environment,
            )
        else:
            assembly = build_application(
                llm=llm,
                memory_mode="remote",
                dotenv_path=dotenv_path,
                environment=environment,
            )
            # Redis is lazy in redis-py; a ping makes infrastructure failure
            # distinguishable from a genuine lifecycle assertion failure.
            if assembly.redis_client is not None:
                await assembly.redis_client.ping()

        first = await _run_once(
            assembly,
            llm,
            message="推荐房源",
            user_id="eval-s15",
            session_id="eval-s15-conv-a",
        )
        second = await _run_once(
            assembly,
            llm,
            message="排除 B，因为离地铁太远",
            user_id="eval-s15",
            session_id="eval-s15-conv-a",
        )
        recall = await _run_once(
            assembly,
            llm,
            message="新会话：我之前为什么不要 B？",
            user_id="eval-s15",
            session_id="eval-s15-conv-b",
        )
        isolated = await _run_once(
            assembly,
            llm,
            message="新会话：我之前为什么不要 B？",
            user_id="eval-s15-other-user",
            session_id="eval-s15-conv-c",
        )

        first_events = _event_names(first)
        second_events = _event_names(second)
        recall_events = _event_names(recall)
        second_memory = any(
            event.type == EventType.MEMORY_EPISODIC_RECORDED
            and event.payload.get("event_ids")
            for event in second.events
        )
        recall_text = "\n".join(str(message.content) for message in recall.model_messages)
        isolated_text = "\n".join(str(message.content) for message in isolated.model_messages)
        source_event_ids = {event.event_id for event in second.events}
        source_linked = (
            any(
                item.session_id == "eval-s15-conv-a"
                and item.source_event_id in source_event_ids
                for item in stores.episodic.values()
            )
            if stores is not None
            else True
        )
        checks = {
            "memory_lifecycle": _check(
                "memory_lifecycle",
                EventType.MEMORY_WRITE_COMPLETED in second_events
                and second_memory
                and EventType.MEMORY_READ_COMPLETED in recall_events
                and "离地铁太远" in recall_text,
                "A 会话写入事件，B 会话读取事件，并将历史原因注入模型上下文。",
            ),
            "memory_isolation": _check(
                "memory_isolation",
                "离地铁太远" not in isolated_text,
                "不同 user_id 的模型上下文不包含 A 用户的情景记忆。",
            ),
            "context_trace_observable": _check(
                "context_trace_observable",
                EventType.MEMORY_READ_COMPLETED in recall_events
                and any(event.type == EventType.CONTEXT_SNAPSHOT_CREATED for event in recall.events),
                "MemoryReadCompleted 与 ContextSnapshotCreated 均在 Runtime Event Log 中可审计。",
            ),
            "source_event_linkage": CheckResult(
                name="source_event_linkage",
                passed=source_linked,
                applicable=stores is not None,
                detail=(
                    "情景记忆的 source_event_id 能回指本次 Run 的 Event Log。"
                    if stores is not None
                    else "远程模式不在本进程内展开 Chroma 文档；由 Memory backend 集成测试负责。"
                ),
            ),
            "runtime_completion": _check(
                "runtime_completion",
                all(item.result.status.value == "completed" for item in (first, second, recall, isolated)),
                "四次 Runtime 运行均正常结束。",
            ),
        }
        passed = all(item.passed for item in checks.values())
        return ScenarioResult(
            scenario_id="S15_memory_lifecycle",
            name="跨会话记忆召回排除原因",
            passed=passed,
            scores={
                "memory_lifecycle": 1.0 if checks["memory_lifecycle"].passed else 0.0,
                "memory_isolation": 1.0 if checks["memory_isolation"].passed else 0.0,
                "context_trace_observable": 1.0 if checks["context_trace_observable"].passed else 0.0,
                "overall": 1.0 if passed else 0.0,
            },
            checks=checks,
            actual_tools=("recommend_rental_listings", "save_rental_listing_decision"),
            status=recall.result.status.value,
            answer=recall.result.final_message,
            run_id=recall.result.run_id,
            latency_ms=round((time.perf_counter() - started) * 1000, 3),
        )
    except (ConnectionError, OSError, RuntimeError) as exc:
        if mode != "remote":
            raise
        return ScenarioResult(
            scenario_id="S15_memory_lifecycle",
            name="跨会话记忆召回排除原因",
            passed=False,
            scores={"overall": 0.0},
            checks={},
            evaluation_status="skipped_infrastructure",
            skip_reason=f"Redis/Chroma 不可用：{type(exc).__name__}: {exc}",
            latency_ms=round((time.perf_counter() - started) * 1000, 3),
        )
    finally:
        close = locals().get("assembly")
        if close is not None:
            await close.close()


__all__ = ["InMemoryLifecycleStores", "run_memory_lifecycle"]
