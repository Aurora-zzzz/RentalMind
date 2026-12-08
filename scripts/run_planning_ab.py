"""Compare always-planning with the Runtime's complexity-gated planning.

This is an offline design experiment.  Both arms use the same deterministic
Fake LLM, fixtures and Tool Registry; only the complexity classifier changes.
The result measures planning/understanding overhead and verifies that tool
traces remain identical for the same scenario set.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from run_eval import _factory  # noqa: E402
from rentalmind.evaluation.legacy import load_agent_scenarios  # noqa: E402
from rentalmind.runtime.events import EventType  # noqa: E402
from rentalmind.understanding.complexity import (  # noqa: E402
    ComplexityClass,
    ComplexityDecision,
)


class AlwaysUnderstandClassifier:
    """Control arm: force one bounded understanding pass for every request."""

    def classify(self, user_message: str) -> ComplexityDecision:
        del user_message
        return ComplexityDecision(
            primary_class=ComplexityClass.MULTI_STEP,
            needs_understanding=True,
            reasons=("forced_control_arm",),
            signals=("always_plan_control",),
        )


@dataclass(frozen=True, slots=True)
class ArmResult:
    arm: str
    total: int
    completed: int
    tool_trace_matches: int
    understanding_runs: int
    plan_created: int
    plan_skipped: int
    model_calls: int
    average_latency_ms: float

    def to_dict(self) -> dict[str, object]:
        return {
            "arm": self.arm,
            "total": self.total,
            "completed": self.completed,
            "tool_trace_matches": self.tool_trace_matches,
            "understanding_runs": self.understanding_runs,
            "plan_created": self.plan_created,
            "plan_skipped": self.plan_skipped,
            "model_calls": self.model_calls,
            "average_latency_ms": self.average_latency_ms,
        }


async def _run_arm(scenarios, arm: str) -> ArmResult:
    completed = 0
    traces: list[tuple[str, ...]] = []
    understanding_runs = 0
    plan_created = 0
    plan_skipped = 0
    model_calls = 0
    latencies: list[float] = []

    for scenario in scenarios:
        started = time.perf_counter()
        runtime, llm = _factory(scenario)
        if arm == "always_plan":
            runtime.complexity_classifier = AlwaysUnderstandClassifier()
        try:
            result = await runtime.run(
                user_message=scenario.turns[0],
                user_id=scenario.user_id,
                session_id=scenario.session_id,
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
                    # A completed Run does not become mutable.  The next
                    # ordinary conversational turn is a new Run sharing the
                    # same session and domain decision stores.
                    result = await runtime.run(
                        user_message=turn,
                        user_id=scenario.user_id,
                        session_id=scenario.session_id,
                    )
                run_ids.append(result.run_id)
            unique_run_ids = tuple(dict.fromkeys(run_ids))
            events = tuple(
                event
                for run_id in unique_run_ids
                for event in runtime.event_log.for_run(run_id)
            )
            traces.append(
                tuple(
                    str((event.payload.get("message") or {}).get("name"))
                    for event in events
                    if event.type == EventType.TOOL_RESULT_RECORDED
                    and isinstance(event.payload.get("message"), dict)
                )
            )
            if result.status.value == "completed":
                completed += 1
            understanding_runs += sum(
                event.type == EventType.REQUEST_UNDERSTANDING_COMPLETED for event in events
            )
            plan_created += sum(event.type == EventType.PLAN_CREATED for event in events)
            plan_skipped += sum(event.type == EventType.PLAN_COMPILATION_SKIPPED for event in events)
            model_calls += sum(event.type == EventType.MODEL_CALL_COMPLETED for event in events)
            latencies.append((time.perf_counter() - started) * 1000)
        finally:
            close = getattr(runtime, "close", None)
            if close is not None:
                maybe = close()
                if hasattr(maybe, "__await__"):
                    await maybe

    # The same deterministic responder should produce the same capability
    # trace in both arms.  This is the primary correctness invariant.
    reference = tuple(scenario.expected_tools for scenario in scenarios)
    matches = sum(actual == expected for actual, expected in zip(traces, reference))
    return ArmResult(
        arm=arm,
        total=len(scenarios),
        completed=completed,
        tool_trace_matches=matches,
        understanding_runs=understanding_runs,
        plan_created=plan_created,
        plan_skipped=plan_skipped,
        model_calls=model_calls,
        average_latency_ms=round(sum(latencies) / len(latencies), 3) if latencies else 0.0,
    )


async def run(args: argparse.Namespace) -> int:
    scenarios = [item for item in load_agent_scenarios(args.catalog) if item.scenario_id != "S15_memory_lifecycle"]
    if args.limit is not None:
        scenarios = scenarios[: args.limit]
    if not scenarios:
        raise SystemExit("no scenarios available")
    gated = await _run_arm(scenarios, "complexity_gate")
    always = await _run_arm(scenarios, "always_plan")
    payload = {
        "experiment": "planning_complexity_gate_ab",
        "scenario_count": len(scenarios),
        "arms": [gated.to_dict(), always.to_dict()],
        "interpretation": {
            "correctness_invariant": "tool_trace_matches == total",
            "overhead_metric": "understanding_runs and plan_created",
            "token_cost": "Fake LLM has no provider usage; real token cost is unavailable in this offline experiment",
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    if any(item.tool_trace_matches != item.total or item.completed != item.total for item in (gated, always)):
        return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--catalog",
        type=Path,
        default=PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json",
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "data" / "eval" / "planning_ab_report.json",
    )
    raise SystemExit(asyncio.run(run(parser.parse_args())))
