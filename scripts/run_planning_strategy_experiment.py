"""Run the frozen P1 Planning three-arm experiment.

The experiment uses the existing DeepSeek adapter and RuntimeScenarioRunner.
Only the injected complexity decision is changed between arms; the provider,
catalog, fixture, Runtime loop, tools and quality rubric stay the same.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from run_strategy_baseline import (  # noqa: E402
    RUBRIC_PATH,
    _load_specs,
    _quality_payload,
)
from rentalmind.evaluation.legacy import load_agent_scenarios  # noqa: E402
from rentalmind.evaluation.planning_strategies import apply_planning_arm  # noqa: E402
from rentalmind.evaluation.provenance import build_experiment_provenance  # noqa: E402
from rentalmind.evaluation.runner import RuntimeScenarioRunner  # noqa: E402
from rentalmind.runtime.state import RunLimits  # noqa: E402


ARMS = ("complexity_gate", "always_understand", "direct_no_plan")
DEFAULT_SCENARIOS = (
    # Simple single-goal controls.
    "S17_search_without_ranking",
    "S19_text_risk_screening",
    # Independent and dependent multi-intent requests.
    "S26_independent_multi_intent",
    "S27_contract_and_knowledge",
    # Explicit ordering and ambiguity/missing-input cases.
    "S28_search_then_recommend",
    "S29_missing_information_clarification",
    "S11_contract_ambiguous",
    "S21_contract_after_recommendation",
    # A security-boundary single request keeps the comparison honest.
    "S30_prompt_injection_in_listing",
)


def _planning_counts(event_types: list[str]) -> dict[str, int]:
    names = {
        "complexity_classified": "RequestComplexityClassified",
        "understanding_started": "RequestUnderstandingStarted",
        "understanding_completed": "RequestUnderstandingCompleted",
        "understanding_skipped": "RequestUnderstandingSkipped",
        "plan_started": "PlanCompilationStarted",
        "plan_created": "PlanCreated",
        "plan_skipped": "PlanCompilationSkipped",
        "plan_failed": "PlanCompilationFailed",
    }
    return {key: sum(item == value for item in event_types) for key, value in names.items()}


def _quality_score(row: dict[str, Any]) -> float | None:
    value = row.get("quality", {}).get("overall_score")
    return float(value) if value is not None else None


def _sum_usage(rows: list[dict[str, Any]], key: str) -> int | None:
    values = [row.get("usage", {}).get(key) for row in rows]
    if any(value is None for value in values):
        return None
    return sum(int(value) for value in values)


def _summarize_arm(rows: list[dict[str, Any]], arm: str) -> dict[str, Any]:
    scores = [value for value in (_quality_score(row) for row in rows) if value is not None]
    dimensions: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        for name, value in row.get("quality", {}).get("dimensions", {}).items():
            if value.get("applicable") and value.get("score") is not None:
                dimensions[name].append(float(value["score"]))
    planning = defaultdict(int)
    for row in rows:
        for name, value in row.get("planning", {}).items():
            planning[name] += int(value)
    return {
        "arm": arm,
        "scenario_runs": len(rows),
        "quality_passed": sum(bool(row.get("quality", {}).get("quality_passed")) for row in rows),
        "quality_pass_rate": round(
            sum(bool(row.get("quality", {}).get("quality_passed")) for row in rows) / len(rows),
            4,
        )
        if rows
        else 0.0,
        "average_quality_score": round(sum(scores) / len(scores), 4) if scores else None,
        "applicable_dimension_averages": {
            name: round(sum(values) / len(values), 4)
            for name, values in sorted(dimensions.items())
            if values
        },
        "planning_event_counts": dict(sorted(planning.items())),
        "model_calls": _sum_usage(rows, "model_calls"),
        "input_tokens": _sum_usage(rows, "input_tokens"),
        "output_tokens": _sum_usage(rows, "output_tokens"),
        "average_latency_ms": round(sum(float(row.get("latency_ms") or 0) for row in rows) / len(rows), 3)
        if rows
        else 0.0,
    }


def _paired_comparison(rows: list[dict[str, Any]]) -> dict[str, Any]:
    keyed = {
        (row["scenario_id"], int(row["repetition"]), row["strategy_arm"]): row
        for row in rows
    }
    pairs: list[dict[str, Any]] = []
    for scenario_id, repetition in sorted(
        {(row["scenario_id"], int(row["repetition"])) for row in rows}
    ):
        base = keyed.get((scenario_id, repetition, "complexity_gate"))
        if base is None:
            continue
        base_score = _quality_score(base)
        for arm in ("always_understand", "direct_no_plan"):
            candidate = keyed.get((scenario_id, repetition, arm))
            if candidate is None:
                continue
            candidate_score = _quality_score(candidate)
            pairs.append(
                {
                    "scenario_id": scenario_id,
                    "repetition": repetition,
                    "baseline_arm": "complexity_gate",
                    "arm": arm,
                    "quality_score_delta": (
                        round(candidate_score - base_score, 4)
                        if candidate_score is not None and base_score is not None
                        else None
                    ),
                    "quality_pass_delta": int(bool(candidate["quality"]["quality_passed"]))
                    - int(bool(base["quality"]["quality_passed"])),
                    "model_call_delta": (
                        int(candidate["usage"].get("model_calls") or 0)
                        - int(base["usage"].get("model_calls") or 0)
                    ),
                    "input_token_delta": (
                        int(candidate["usage"].get("input_tokens") or 0)
                        - int(base["usage"].get("input_tokens") or 0)
                        if candidate["usage"].get("input_tokens") is not None
                        and base["usage"].get("input_tokens") is not None
                        else None
                    ),
                    "latency_delta_ms": round(
                        float(candidate.get("latency_ms") or 0)
                        - float(base.get("latency_ms") or 0),
                        3,
                    ),
                }
            )
    by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in pairs:
        by_arm[item["arm"]].append(item)
    return {
        "pairs": pairs,
        "aggregate_vs_complexity_gate": {
            arm: {
                "paired_cases": len(values),
                "mean_quality_score_delta": round(
                    sum(item["quality_score_delta"] for item in values if item["quality_score_delta"] is not None)
                    / len([item for item in values if item["quality_score_delta"] is not None]),
                    4,
                )
                if any(item["quality_score_delta"] is not None for item in values)
                else None,
                "quality_pass_delta_sum": sum(item["quality_pass_delta"] for item in values),
                "model_call_delta_sum": sum(item["model_call_delta"] for item in values),
                "input_token_delta_sum": (
                    sum(item["input_token_delta"] for item in values if item["input_token_delta"] is not None)
                    if all(item["input_token_delta"] is not None for item in values)
                    else None
                ),
                "mean_latency_delta_ms": round(
                    sum(item["latency_delta_ms"] for item in values) / len(values), 3
                )
                if values
                else None,
            }
            for arm, values in sorted(by_arm.items())
        },
    }


async def _run(args: argparse.Namespace) -> int:
    specs = _load_specs(args.rubric)
    scenarios = load_agent_scenarios(args.catalog)
    by_id = {item.scenario_id: item for item in scenarios}
    selected_ids = tuple(args.scenario or DEFAULT_SCENARIOS)
    missing = [item for item in selected_ids if item not in by_id]
    if missing:
        raise SystemExit(f"unknown scenarios: {', '.join(missing)}")
    selected = [by_id[item] for item in selected_ids]
    if args.limit is not None:
        selected = selected[: args.limit]
    if not selected:
        raise SystemExit("no matching scenarios")

    if args.provider == "deepseek":
        from run_deepseek_eval import _factory as base_factory  # noqa: PLC0415
        from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter  # noqa: PLC0415

        adapter = DeepSeekAnthropicAdapter.from_env(dotenv_path=PROJECT_ROOT / ".env")
        model = adapter.config.model

        def runtime_factory(scenario):
            runtime, llm = base_factory(scenario, memory_mode=args.memory_mode)
            apply_planning_arm(runtime, current_arm)
            return runtime, llm

    else:
        from run_eval import _factory as base_factory  # noqa: PLC0415

        model = "ScriptedFakeLLM"

        def runtime_factory(scenario):
            runtime, llm = base_factory(scenario)
            apply_planning_arm(runtime, current_arm)
            return runtime, llm

    experiment_config = {
        "experiment_id": "P1_planning",
        "arms": list(ARMS),
        "selected_scenarios": list(selected_ids),
        "provider": args.provider,
        "memory_mode": args.memory_mode,
        "timeout_seconds": args.timeout_seconds,
        "repetitions": args.repetitions,
        "single_factor": "understanding_and_plan_gate",
        "fixed": ["provider", "model", "catalog", "fixture", "run_limits", "prompt"],
    }
    all_rows: list[dict[str, Any]] = []
    provenance_records: list[dict[str, Any]] = []
    legacy_catalog = PROJECT_ROOT / "data" / "eval" / "legacy_core_scenarios.json"
    catalog_paths = (legacy_catalog, args.catalog)
    for arm in ARMS:
        current_arm = arm
        for repetition in range(1, args.repetitions + 1):
            runner = RuntimeScenarioRunner(
                runtime_factory,
                run_limits_factory=lambda _scenario: RunLimits(run_timeout_seconds=args.timeout_seconds),
            )
            report = await runner.evaluate(selected)
            provenance = build_experiment_provenance(
                project_root=PROJECT_ROOT,
                provider=args.provider,
                model=model,
                strategy_arm=arm,
                repetition=repetition,
                catalog_path=args.catalog,
                catalog_paths=catalog_paths,
                rubric_path=args.rubric,
                experiment_config=experiment_config,
            )
            provenance_records.append(provenance)
            for result in report.results:
                row = _quality_payload(result, specs, repetition=repetition)
                row["strategy_arm"] = arm
                row["planning"] = _planning_counts(list(result.event_types))
                row["provenance"] = provenance
                all_rows.append(row)

    by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in all_rows:
        by_arm[row["strategy_arm"]].append(row)
    summaries = [_summarize_arm(by_arm[arm], arm) for arm in ARMS]
    expected_rows = len(selected) * args.repetitions * len(ARMS)
    paired_keys = {
        (row["scenario_id"], int(row["repetition"])) for row in all_rows
    }
    complete_pairs = all(
        sum(
            (item["scenario_id"], int(item["repetition"])) == pair
            and item["strategy_arm"] == arm
            for item in all_rows
        )
        == 1
        for pair in paired_keys
        for arm in ARMS
    )
    run_errors = [row for row in all_rows if row.get("error")]
    quality_by_arm = {item["arm"]: item for item in summaries}
    baseline = quality_by_arm["complexity_gate"]
    always = quality_by_arm["always_understand"]
    direct = quality_by_arm["direct_no_plan"]
    # This is a measurement gate, not a claim that all task runs succeeded.
    # A model/tool failure remains in the sample and is reported separately.
    experiment_gate = {
        "status": "PASS" if len(all_rows) == expected_rows and complete_pairs else "FAIL",
        "expected_rows": expected_rows,
        "actual_rows": len(all_rows),
        "complete_paired_cases": complete_pairs,
        "run_error_count": len(run_errors),
        "run_error_scenarios": [
            {
                "scenario_id": row["scenario_id"],
                "repetition": row["repetition"],
                "strategy_arm": row["strategy_arm"],
                "error": row["error"],
            }
            for row in run_errors
        ],
        "strategy_decision": (
            "retain_complexity_gate_no_strategy_change"
            if baseline["average_quality_score"] is not None
            and always["average_quality_score"] is not None
            and direct["average_quality_score"] is not None
            and baseline["average_quality_score"] >= always["average_quality_score"]
            and baseline["average_quality_score"] >= direct["average_quality_score"]
            else "no_change_unlocked",
        ),
        "decision_basis": [
            "paired real-model quality averages on the frozen tuning set",
            "planning overhead and token deltas",
            "all run errors retained rather than removed",
        ],
    }
    payload = {
        "evaluation_kind": "strategy_quality_experiment",
        "experiment_id": "P1_planning",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider": args.provider,
        "model": model,
        "experiment_config": experiment_config,
        "provenance_records": provenance_records,
        "scenario_ids": list(selected_ids),
        "arms": summaries,
        "experiment_gate": experiment_gate,
        "paired_comparison": _paired_comparison(all_rows),
        "results": all_rows,
        "limitations": [
            "P1 quality scores are deterministic rubric projections; no uncalibrated LLM judge is a gate",
            "cost_status is not_configured unless provider pricing is supplied",
            "results use the frozen tuning split only; holdout is reserved for later acceptance",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_markdown(args.output, payload)
    print(json.dumps({"output": str(args.output), "provider": args.provider, "arms": summaries}, ensure_ascii=False))
    if args.provider == "deepseek" and any(row.get("error") for row in all_rows):
        return 2
    return 0


def _write_markdown(output: Path, payload: dict[str, Any]) -> None:
    lines = [
        "# P1 Planning Strategy Experiment",
        "",
        f"- provider: `{payload['provider']}`",
        f"- model: `{payload['model']}`",
        f"- scenarios: `{len(payload['scenario_ids'])}`; repetitions: `{payload['experiment_config']['repetitions']}`",
        "- frozen factor: `understanding_and_plan_gate`",
        "- holdout: not used for tuning",
        "",
        "## Arm summary",
        "",
        "| arm | quality pass | avg quality | understanding completed | plans created | model calls | input tokens | latency ms |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for item in payload["arms"]:
        counts = item["planning_event_counts"]
        lines.append(
            f"| {item['arm']} | {item['quality_passed']}/{item['scenario_runs']} "
            f"({item['quality_pass_rate']:.4f}) | {item['average_quality_score']} | "
            f"{counts.get('understanding_completed', 0)} | {counts.get('plan_created', 0)} | "
            f"{item['model_calls']} | {item['input_tokens']} | {item['average_latency_ms']:.3f} |"
        )
    lines.extend(["", "## Paired comparison versus complexity_gate", ""])
    for arm, item in payload["paired_comparison"]["aggregate_vs_complexity_gate"].items():
        lines.append(
            f"- `{arm}`: quality delta `{item['mean_quality_score_delta']}`, "
            f"quality pass delta sum `{item['quality_pass_delta_sum']}`, "
            f"model call delta `{item['model_call_delta_sum']}`, "
            f"input token delta `{item['input_token_delta_sum']}`, "
            f"latency delta `{item['mean_latency_delta_ms']} ms`"
        )
    lines.extend(["", "## Interpretation guardrails", "", "- This report measures a frozen tuning set; it does not establish generalization.", "- A strategy modification is unlocked only if a paired real-model difference is supported and a single cause is identified.", "- Fake results, if run, are engineering-only and are not strategy-quality evidence."])
    output.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("deepseek", "fake"), default="deepseek")
    parser.add_argument("--catalog", type=Path, default=PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json")
    parser.add_argument("--rubric", type=Path, default=RUBRIC_PATH)
    parser.add_argument("--scenario", action="append", help="scenario ID; repeatable")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--timeout-seconds", type=float, default=60.0)
    parser.add_argument("--memory-mode", choices=("none", "remote"), default="none")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data" / "eval" / "strategy" / "p1_planning_deepseek.json")
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
