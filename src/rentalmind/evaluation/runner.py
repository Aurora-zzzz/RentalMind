"""Run migrated scenarios through the current Runtime."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from ..runtime.events import EventType
from ..runtime.state import RunLimits, RunResult
from .assertions import run_deterministic_checks
from .models import EvaluationReport, Scenario, ScenarioResult


RuntimeFactory = Callable[[Scenario], tuple[Any, Any]]
RunLimitsFactory = Callable[[Scenario], RunLimits | None]


class RuntimeScenarioRunner:
    """Adapt a scenario catalog to one canonical Runtime execution.

    ``runtime_factory`` must return ``(runtime, llm)``.  A fresh graph per
    scenario is recommended so session state from one case cannot leak into
    another case.  The runner itself never calls a provider-specific API.
    """

    def __init__(
        self,
        runtime_factory: RuntimeFactory,
        *,
        run_limits_factory: RunLimitsFactory | None = None,
    ) -> None:
        self.runtime_factory = runtime_factory
        self.run_limits_factory = run_limits_factory

    async def run_one(self, scenario: Scenario) -> ScenarioResult:
        started = time.perf_counter()
        runtime = None
        try:
            runtime, llm = self.runtime_factory(scenario)
            limits = (
                self.run_limits_factory(scenario)
                if self.run_limits_factory is not None
                else None
            )
            run_kwargs: dict[str, Any] = {
                "user_message": scenario.turns[0],
                "user_id": scenario.user_id,
                "session_id": scenario.session_id,
            }
            if limits is not None:
                run_kwargs["limits"] = limits
            result: RunResult = await runtime.run(
                **run_kwargs,
            )
            run_ids = [result.run_id]
            for turn in scenario.turns[1:]:
                if result.status.value == "waiting_user":
                    result = await runtime.resume(
                        run_id=result.run_id,
                        user_message=turn,
                        user_id=scenario.user_id,
                        session_id=scenario.session_id,
                    )
                else:
                    # A catalog scenario may model ordinary conversational
                    # turns after a completed Run.  The HTTP contract creates
                    # a new Run for that case; the session/decision stores
                    # preserve the cross-run context.  Do not silently drop
                    # the later turn just because the previous Run completed.
                    turn_kwargs: dict[str, Any] = {
                        "user_message": turn,
                        "user_id": scenario.user_id,
                        "session_id": scenario.session_id,
                    }
                    if limits is not None:
                        turn_kwargs["limits"] = limits
                    result = await runtime.run(**turn_kwargs)
                run_ids.append(result.run_id)

            unique_run_ids = tuple(dict.fromkeys(run_ids))
            events = tuple(
                event.to_dict()
                for run_id in unique_run_ids
                for event in runtime.event_log.for_run(run_id)
            )
            artifact = _artifact_from_run(result, events, llm)
            checks, scores, passed = run_deterministic_checks(scenario, artifact)
            return ScenarioResult(
                scenario_id=scenario.scenario_id,
                name=scenario.name,
                passed=passed,
                scores=scores,
                checks=checks,
                actual_tools=tuple(artifact.get("tool_names", ())),
                requested_tool_names=tuple(artifact.get("requested_tool_names", ())),
                tool_results=tuple(artifact.get("tool_results", ())),
                event_types=tuple(str(item.get("type")) for item in events),
                status=str(result.status.value),
                answer=result.final_message,
                run_id=result.run_id,
                latency_ms=round((time.perf_counter() - started) * 1000, 3),
                error=result.error,
                usage=dict(artifact.get("usage") or {}),
            )
        except Exception as exc:  # noqa: BLE001 - a failed case belongs in the report
            return ScenarioResult(
                scenario_id=scenario.scenario_id,
                name=scenario.name,
                passed=False,
                scores={"task_completion": 0.0, "overall": 0.0},
                checks={},
                requested_tool_names=(),
                tool_results=(),
                event_types=(),
                latency_ms=round((time.perf_counter() - started) * 1000, 3),
                error=f"{type(exc).__name__}: {exc}",
            )
        finally:
            if runtime is not None:
                close = getattr(runtime, "close", None)
                if close is not None:
                    maybe = close()
                    if hasattr(maybe, "__await__"):
                        await maybe

    async def evaluate(self, scenarios: Iterable[Scenario]) -> EvaluationReport:
        results = [await self.run_one(scenario) for scenario in scenarios]
        return EvaluationReport.from_results(results)


def _artifact_from_run(result: RunResult, events: tuple[Mapping[str, Any], ...], llm: Any) -> dict[str, Any]:
    tool_results: list[dict[str, Any]] = []
    for event in events:
        if event.get("type") != EventType.TOOL_RESULT_RECORDED:
            continue
        payload = event.get("payload") or {}
        message = payload.get("message") if isinstance(payload, Mapping) else None
        if not isinstance(message, Mapping):
            continue
        content = message.get("content")
        if not isinstance(content, Mapping):
            continue
        tool_results.append(
            {
                "tool_name": message.get("name"),
                "tool_call_id": message.get("tool_call_id"),
                "status": content.get("status"),
                "output": content.get("output"),
                "error": content.get("error"),
            }
        )
    # ``duplicate_tool_call`` is a Runtime policy rejection, not an executed
    # capability.  Keep it in the raw tool result/event trail for audit, but
    # do not count it as part of the executed capability trajectory.
    trajectory_entries: list[tuple[str, str]] = []
    trajectory_positions: dict[str, int] = {}
    for item in tool_results:
        name = str(item.get("tool_name") or "")
        if not name:
            continue
        if (
            item.get("status") == "rejected"
            and isinstance(item.get("error"), Mapping)
            and item["error"].get("code") in {
                "duplicate_tool_call",
                "capability_blocked",
                "budget_exceeded",
                "retry_budget_exceeded",
            }
        ):
            continue
        status = str(item.get("status") or "")
        previous = trajectory_positions.get(name)
        if previous is not None and status == "success" and trajectory_entries[previous][1] != "success":
            # A malformed/failed argument attempt followed by a successful
            # retry is one logical capability, while both records stay in the
            # raw audit trail above.
            trajectory_entries[previous] = (name, status)
            continue
        trajectory_entries.append((name, status))
        trajectory_positions[name] = len(trajectory_entries) - 1
    tool_names = [name for name, _ in trajectory_entries]
    requested_tool_names = [
        str(event.get("payload", {}).get("tool_name"))
        for event in events
        if event.get("type") == EventType.TOOL_CALL_REQUESTED
        and event.get("payload", {}).get("tool_name")
    ]
    model_tool_messages: list[Mapping[str, Any]] = []
    for call in getattr(llm, "calls", ()):
        for message in getattr(call, "messages", ()):
            if getattr(message, "role", None) == "tool":
                model_tool_messages.append(message.to_dict())
    if not model_tool_messages:
        # Real adapters need not expose FakeLLM's debug ``calls`` list.  The
        # EventLog still proves whether a later model turn received a prior
        # ToolResult message, so project that canonical evidence here.
        tool_events = [
            event
            for event in events
            if event.get("type") == EventType.TOOL_RESULT_RECORDED
        ]
        first_tool_seq = min(
            (int(event.get("seq", 0)) for event in tool_events),
            default=0,
        )
        has_later_model_turn = any(
            event.get("type") == EventType.MODEL_TURN_STARTED
            and int(event.get("seq", 0)) > first_tool_seq
            for event in events
        )
        if has_later_model_turn:
            model_tool_messages.extend(
                event.get("payload", {}).get("message")
                for event in tool_events
                if isinstance(event.get("payload", {}).get("message"), Mapping)
            )
    return {
        "run_id": result.run_id,
        "status": result.status.value,
        "answer": result.final_message,
        "error": result.error,
        "events": list(events),
        "tool_results": tool_results,
        "tool_names": tool_names,
        "requested_tool_names": requested_tool_names,
        "model_tool_messages": model_tool_messages,
        "usage": _usage_from_events(events),
    }


def _usage_from_events(events: tuple[Mapping[str, Any], ...]) -> dict[str, Any]:
    """Project auditable per-run model usage without provider-specific state."""

    input_tokens = 0
    output_tokens = 0
    calls = 0
    usage_records = 0
    providers: set[str] = set()
    models: set[str] = set()
    for event in events:
        event_type = str(event.get("type") or "")
        payload = event.get("payload")
        if not isinstance(payload, Mapping):
            continue
        usage = payload.get("usage")
        metadata = payload.get("provider_metadata")
        if event_type == EventType.MODEL_CALL_COMPLETED and isinstance(usage, Mapping):
            calls += 1
            if "input_tokens" in usage or "output_tokens" in usage:
                usage_records += 1
                input_tokens += int(usage.get("input_tokens") or 0)
                output_tokens += int(usage.get("output_tokens") or 0)
            if isinstance(metadata, Mapping):
                if metadata.get("provider"):
                    providers.add(str(metadata["provider"]))
                if metadata.get("model"):
                    models.add(str(metadata["model"]))
        elif event_type == EventType.CONTEXT_COMPACTION_COMPLETED:
            summary_usage = payload.get("summary_usage")
            summary_metadata = payload.get("summary_provider_metadata")
            if isinstance(summary_usage, Mapping):
                calls += 1
                if "input_tokens" in summary_usage or "output_tokens" in summary_usage:
                    usage_records += 1
                    input_tokens += int(summary_usage.get("input_tokens") or 0)
                    output_tokens += int(summary_usage.get("output_tokens") or 0)
                if isinstance(summary_metadata, Mapping):
                    if summary_metadata.get("provider"):
                        providers.add(str(summary_metadata["provider"]))
                    if summary_metadata.get("model"):
                        models.add(str(summary_metadata["model"]))
    return {
        "model_calls": calls,
        "input_tokens": input_tokens if usage_records else None,
        "output_tokens": output_tokens if usage_records else None,
        "usage_status": "available" if usage_records else "unavailable",
        "providers": sorted(providers),
        "models": sorted(models),
        "cost_status": "not_configured",
    }


__all__ = ["RuntimeScenarioRunner", "RuntimeFactory", "RunLimitsFactory"]
