"""Run P2 Context three-arm strategy comparison."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from run_strategy_baseline import RUBRIC_PATH, _load_specs, _quality_payload  # noqa: E402
from rentalmind.context.compactor import RunContextCompactor  # noqa: E402
from rentalmind.context.summarizer import LLMContextSummaryClient  # noqa: E402
from rentalmind.evaluation.context_strategies import (  # noqa: E402
    RecentMessageTruncateCompactor,
    StructuredFactsPlusRecentCompactor,
    build_context_budget,
)
from rentalmind.evaluation.legacy import load_agent_scenarios  # noqa: E402
from rentalmind.evaluation.provenance import build_experiment_provenance  # noqa: E402
from rentalmind.evaluation.runner import RuntimeScenarioRunner  # noqa: E402
from rentalmind.runtime.state import RunLimits  # noqa: E402


ARMS = ("current_compactor", "recent_message_truncate", "structured_facts_plus_recent")
SOURCE_SCENARIO = "S01_recommend_budget_lighting"


def _long_context_message() -> str:
    noise = "；".join(
        f"历史讨论片段{index}: 只记录背景，不改变用户已确认的约束，也不提供产权或实时库存事实"
        for index in range(160)
    )
    return (
        noise
        + "\n最终请严格遵守这些已确认条件：预算上限 3500 元，整租，优先采光。"
        "请基于演示房源给我推荐，并说明数据不是实时库存。"
    )


def _context_counts(event_types: list[str]) -> dict[str, int]:
    names = {
        "compaction_started": "ContextCompactionStarted",
        "compaction_completed": "ContextCompactionCompleted",
        "compaction_failed": "ContextCompactionFailed",
        "budget_exceeded": "ContextBudgetExceeded",
        "model_calls": "ModelCallCompleted",
        "context_snapshots": "ContextSnapshotCreated",
    }
    return {key: sum(item == value for item in event_types) for key, value in names.items()}


def _summarize(rows: list[dict[str, Any]], arm: str) -> dict[str, Any]:
    scores = [
        float(item["quality"]["overall_score"])
        for item in rows
        if item["quality"].get("overall_score") is not None
    ]
    counts = defaultdict(int)
    for row in rows:
        for key, value in row["context"].items():
            counts[key] += int(value)
    input_values = [row["usage"].get("input_tokens") for row in rows]
    input_available = all(value is not None for value in input_values)
    return {
        "arm": arm,
        "runs": len(rows),
        "quality_passed": sum(bool(row["quality"]["quality_passed"]) for row in rows),
        "quality_pass_rate": round(
            sum(bool(row["quality"]["quality_passed"]) for row in rows) / len(rows), 4
        )
        if rows
        else 0.0,
        "average_quality_score": round(sum(scores) / len(scores), 4) if scores else None,
        "context_event_counts": dict(sorted(counts.items())),
        "input_tokens": sum(int(value) for value in input_values) if input_available else None,
        "output_tokens": (
            sum(int(row["usage"].get("output_tokens") or 0) for row in rows)
            if all(row["usage"].get("output_tokens") is not None for row in rows)
            else None
        ),
        "average_latency_ms": round(sum(float(row.get("latency_ms") or 0) for row in rows) / len(rows), 3)
        if rows
        else 0.0,
    }


async def _run(args: argparse.Namespace) -> int:
    specs = _load_specs(args.rubric)
    catalog = load_agent_scenarios(args.catalog)
    source = next((item for item in catalog if item.scenario_id == SOURCE_SCENARIO), None)
    if source is None:
        raise SystemExit(f"missing source scenario {SOURCE_SCENARIO}")
    scenario = replace(source, turns=(_long_context_message(),))

    if args.provider == "deepseek":
        from run_deepseek_eval import _factory as base_factory  # noqa: PLC0415
        from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter  # noqa: PLC0415

        adapter = DeepSeekAnthropicAdapter.from_env(dotenv_path=PROJECT_ROOT / ".env")
        model = adapter.config.model
    else:
        from run_eval import _factory as base_factory  # noqa: PLC0415

        adapter = None
        model = "ScriptedFakeLLM"

    config = {
        "experiment_id": "P2_context",
        "arms": list(ARMS),
        "source_scenario": SOURCE_SCENARIO,
        "context_budget": build_context_budget().__dict__ if hasattr(build_context_budget(), "__dict__") else str(build_context_budget()),
        "provider": args.provider,
        "repetitions": args.repetitions,
        "single_factor": "context_projection",
        "fixed": ["raw_messages", "provider", "model", "budget", "tools", "memory", "catalog"],
    }
    all_rows: list[dict[str, Any]] = []
    provenance_records: list[dict[str, Any]] = []
    current_arm = "current_compactor"

    def runtime_factory(current_scenario):
        runtime, llm = base_factory(
            current_scenario,
            memory_mode="none",
        ) if args.provider == "deepseek" else base_factory(current_scenario)
        budget = build_context_budget()
        if current_arm == "current_compactor":
            if adapter is None:
                runtime.context_compactor = RunContextCompactor(budget=budget)
            else:
                runtime.context_compactor = RunContextCompactor(
                    budget=budget,
                    summary_client=LLMContextSummaryClient(llm),
                )
        elif current_arm == "recent_message_truncate":
            runtime.context_compactor = RecentMessageTruncateCompactor(budget=budget)
        else:
            runtime.context_compactor = StructuredFactsPlusRecentCompactor(budget=budget)
        return runtime, llm

    legacy_catalog = PROJECT_ROOT / "data" / "eval" / "legacy_core_scenarios.json"
    for arm in ARMS:
        current_arm = arm
        for repetition in range(1, args.repetitions + 1):
            runner = RuntimeScenarioRunner(
                runtime_factory,
                run_limits_factory=lambda _scenario: RunLimits(run_timeout_seconds=args.timeout_seconds),
            )
            report = await runner.evaluate([scenario])
            provenance = build_experiment_provenance(
                project_root=PROJECT_ROOT,
                provider=args.provider,
                model=model,
                strategy_arm=arm,
                repetition=repetition,
                catalog_path=args.catalog,
                catalog_paths=(legacy_catalog, args.catalog),
                rubric_path=args.rubric,
                experiment_config=config,
            )
            provenance_records.append(provenance)
            result = report.results[0]
            row = _quality_payload(result, specs, repetition=repetition)
            row["strategy_arm"] = arm
            row["context"] = _context_counts(list(result.event_types))
            row["provenance"] = provenance
            all_rows.append(row)

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in all_rows:
        grouped[row["strategy_arm"]].append(row)
    summaries = [_summarize(grouped[arm], arm) for arm in ARMS]
    base_score = next(item["average_quality_score"] for item in summaries if item["arm"] == ARMS[0])
    payload = {
        "evaluation_kind": "strategy_quality_experiment",
        "experiment_id": "P2_context",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider": args.provider,
        "model": model,
        "experiment_config": config,
        "provenance_records": provenance_records,
        "arms": summaries,
        "results": all_rows,
        "decision": "retain_current_compactor_no_strategy_change",
        "decision_basis": "P2 is a measurement comparison; no context strategy is modified from one small long-input set.",
        "limitations": [
            "The long-context input is a focused tuning case, not a general benchmark.",
            "The current compactor arm uses one bounded LLM summary call; the other arms are deterministic baselines.",
            "No holdout scenario was used.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_markdown(args.output, payload)
    print(json.dumps({"output": str(args.output), "provider": args.provider, "arms": summaries}, ensure_ascii=False))
    return 1 if any(row.get("error") for row in all_rows) else 0


def _write_markdown(output: Path, payload: dict[str, Any]) -> None:
    lines = [
        "# P2 Context Strategy Experiment",
        "",
        f"- provider: `{payload['provider']}`",
        f"- model: `{payload['model']}`",
        f"- source scenario: `{SOURCE_SCENARIO}` with one frozen long input",
        "- holdout: not used",
        "",
        "| arm | quality pass | avg quality | compactions | fallback | input tokens | latency ms |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for item in payload["arms"]:
        counts = item["context_event_counts"]
        lines.append(
            f"| {item['arm']} | {item['quality_passed']}/{item['runs']} ({item['quality_pass_rate']:.4f}) | "
            f"{item['average_quality_score']} | {counts.get('compaction_completed', 0)} | "
            f"{counts.get('compaction_failed', 0)} | {item['input_tokens']} | {item['average_latency_ms']:.3f} |"
        )
    lines.extend(["", "## Interpretation", "", "The experiment is intentionally small and does not unlock a production context rewrite. Any failure remains in the JSON result and must be classified before later tuning."])
    output.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("deepseek", "fake"), default="deepseek")
    parser.add_argument("--catalog", type=Path, default=PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json")
    parser.add_argument("--rubric", type=Path, default=RUBRIC_PATH)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--timeout-seconds", type=float, default=120.0)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data" / "eval" / "strategy" / "p2_context_deepseek.json")
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
