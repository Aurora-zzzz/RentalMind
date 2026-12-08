"""Run the current strategy once and emit a provenance-rich quality baseline.

This runner deliberately keeps the strategy-quality layer outside the
Runtime.  ``--provider fake`` is an offline contract regression; only
``--provider deepseek`` is evidence about the configured real model.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from rentalmind.evaluation.legacy import load_agent_scenarios  # noqa: E402
from rentalmind.evaluation.provenance import build_experiment_provenance  # noqa: E402
from rentalmind.evaluation.quality import assess_scenario_quality  # noqa: E402
from rentalmind.evaluation.quality_models import ScenarioQualitySpec  # noqa: E402
from rentalmind.evaluation.runner import RuntimeScenarioRunner  # noqa: E402
from rentalmind.runtime.state import RunLimits  # noqa: E402


RUBRIC_PATH = PROJECT_ROOT / "data" / "eval" / "strategy_quality_rubric_v1.json"


def _load_specs(path: Path) -> dict[str, ScenarioQualitySpec]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {
        spec.scenario_id: spec
        for spec in (ScenarioQualitySpec.from_mapping(item) for item in payload["scenarios"])
    }


def _artifact(result: Any) -> dict[str, Any]:
    checks = {
        name: value.to_dict() if hasattr(value, "to_dict") else value
        for name, value in result.checks.items()
    }
    return {
        "status": result.status,
        "answer": result.answer,
        "tool_names": list(result.actual_tools),
        "tool_results": list(result.tool_results),
        "events": [{"type": value} for value in result.event_types],
        "redundant_tool_calls": sum(
            1 for item in result.tool_results
            if isinstance(item, dict)
            and item.get("status") == "rejected"
            and isinstance(item.get("error"), dict)
            and item["error"].get("code") == "duplicate_tool_call"
        ),
        "checks": checks,
    }


def _quality_payload(
    result: Any,
    specs: dict[str, ScenarioQualitySpec],
    *,
    repetition: int,
) -> dict[str, Any]:
    spec = specs.get(result.scenario_id)
    if spec is None:
        raise ValueError(f"missing quality spec for {result.scenario_id}")
    artifact = _artifact(result)
    assessment = assess_scenario_quality(
        spec,
        artifact,
        engineering_checks=artifact["checks"],
    )
    failed_dimensions = [
        name
        for name, value in assessment.dimensions.items()
        if value.applicable and value.score is not None and value.score < 1.0
    ]
    failure_taxonomy: list[str] = []
    if not result.passed:
        failure_taxonomy.append("engineering_contract")
    if failed_dimensions:
        failure_taxonomy.append("task_quality")
    if result.error:
        failure_taxonomy.append("infrastructure_or_provider")
    if not failure_taxonomy and not assessment.quality_passed:
        failure_taxonomy.append("unclassified_quality")
    return {
        "scenario_id": result.scenario_id,
        "repetition": repetition,
        "name": result.name,
        "passed": result.passed,
        "evaluation_status": result.evaluation_status,
        "engineering_scores": dict(result.scores),
        "engineering_checks": artifact["checks"],
        "quality": assessment.to_dict(),
        "failure_taxonomy": failure_taxonomy,
        "answer": result.answer,
        "actual_tools": list(result.actual_tools),
        "requested_tool_names": list(result.requested_tool_names),
        "tool_results": list(result.tool_results),
        "event_types": list(result.event_types),
        "run_id": result.run_id,
        "latency_ms": result.latency_ms,
        "usage": dict(result.usage),
        "error": result.error,
    }


async def _run(args: argparse.Namespace) -> int:
    specs = _load_specs(args.rubric)
    scenarios = load_agent_scenarios(args.catalog)
    if args.scenario:
        selected = set(args.scenario)
        scenarios = [item for item in scenarios if item.scenario_id in selected]
    if args.limit is not None:
        scenarios = scenarios[: args.limit]
    if not scenarios:
        raise SystemExit("no matching scenarios")

    if args.provider == "fake":
        from run_eval import _factory as factory  # noqa: PLC0415

        runtime_factory = factory
        model = "ScriptedFakeLLM"
    else:
        from run_deepseek_eval import _factory as factory  # noqa: PLC0415
        from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter  # noqa: PLC0415

        adapter = DeepSeekAnthropicAdapter.from_env(dotenv_path=PROJECT_ROOT / ".env")
        model = adapter.config.model

        def runtime_factory(scenario):
            return factory(scenario, memory_mode=args.memory_mode)

    runner = RuntimeScenarioRunner(
        runtime_factory,
        run_limits_factory=lambda _scenario: RunLimits(run_timeout_seconds=args.timeout_seconds),
    )
    all_results: list[dict[str, Any]] = []
    for repetition in range(1, args.repetitions + 1):
        report = await runner.evaluate(scenarios)
        all_results.extend(
            _quality_payload(item, specs, repetition=repetition)
            for item in report.results
        )

    experiment_config = {
        "timeout_seconds": args.timeout_seconds,
        "memory_mode": args.memory_mode,
        "repetitions": args.repetitions,
        "scenario_ids": [item.scenario_id for item in scenarios],
    }
    legacy_catalog = PROJECT_ROOT / "data" / "eval" / "legacy_core_scenarios.json"
    catalog_paths = (
        (args.catalog,)
        if args.catalog.resolve() == legacy_catalog.resolve()
        else (legacy_catalog, args.catalog)
    )
    provenance = build_experiment_provenance(
        project_root=PROJECT_ROOT,
        provider=args.provider,
        model=model,
        strategy_arm="current",
        repetition=1,
        catalog_path=args.catalog,
        catalog_paths=catalog_paths,
        rubric_path=args.rubric,
        experiment_config=experiment_config,
    )
    quality_rows = [item["quality"] for item in all_results]
    metric_values: dict[str, list[float]] = {}
    for row in quality_rows:
        for name, value in row["dimensions"].items():
            if value.get("applicable") and value.get("score") is not None:
                metric_values.setdefault(name, []).append(float(value["score"]))
    quality_summary = {
        "scenario_count": len(all_results),
        "quality_passed": sum(bool(row["quality_passed"]) for row in quality_rows),
        "average_applicable_scores": {
            name: round(sum(values) / len(values), 4)
            for name, values in sorted(metric_values.items())
        },
        "applicable_counts": {name: len(values) for name, values in sorted(metric_values.items())},
        "judge_status": "not_enabled",
    }
    category_counts: dict[str, int] = {}
    total_model_calls = 0
    total_input_tokens = 0
    total_output_tokens = 0
    usage_complete = True
    for row in all_results:
        for category in row["failure_taxonomy"]:
            category_counts[category] = category_counts.get(category, 0) + 1
        usage = row.get("usage") or {}
        total_model_calls += int(usage.get("model_calls") or 0)
        if usage.get("input_tokens") is None or usage.get("output_tokens") is None:
            usage_complete = False
        else:
            total_input_tokens += int(usage["input_tokens"])
            total_output_tokens += int(usage["output_tokens"])
    quality_summary["failure_taxonomy_counts"] = category_counts
    quality_summary["usage_summary"] = {
        "model_calls": total_model_calls,
        "input_tokens": total_input_tokens if usage_complete else None,
        "output_tokens": total_output_tokens if usage_complete else None,
        "usage_status": "available" if usage_complete else "partial_or_unavailable",
        "cost_status": "not_configured",
    }
    payload = {
        "evaluation_kind": "strategy_quality_baseline",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provenance": provenance,
        "quality_summary": quality_summary,
        "results": all_results,
        "limitations": [
            "v1 quality scoring uses deterministic rubric rules; no uncalibrated LLM judge is a gate",
            "cost_status is not_configured unless explicit provider pricing is supplied",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    markdown = [
        "# Strategy Quality Baseline",
        "",
        f"- provider: `{args.provider}`",
        f"- model: `{model}`",
        f"- git_commit: `{provenance.get('git_commit')}`",
        f"- catalog_sha256: `{provenance.get('catalog_sha256')}`",
        f"- rubric_sha256: `{provenance.get('rubric_sha256')}`",
        f"- experiment_config_sha256: `{provenance.get('experiment_config_sha256')}`",
        f"- quality_passed: `{quality_summary['quality_passed']}/{quality_summary['scenario_count']}`",
        f"- judge_status: `{quality_summary['judge_status']}`",
        f"- failure_taxonomy: `{', '.join(f'{name}={count}' for name, count in sorted(quality_summary['failure_taxonomy_counts'].items())) or 'none'}`",
        f"- usage: `{quality_summary['usage_summary']['model_calls']} model calls, {quality_summary['usage_summary']['input_tokens']} input tokens, {quality_summary['usage_summary']['output_tokens']} output tokens`",
        "- cost_status: `not_configured`",
        "",
        "## Quality averages",
        "",
        "| dimension | average | applicable cases |",
        "| --- | ---: | ---: |",
    ]
    markdown.extend(
        f"| {name} | {value:.4f} | {quality_summary['applicable_counts'][name]} |"
        for name, value in quality_summary["average_applicable_scores"].items()
    )
    markdown.extend(["", "## Failures", ""])
    markdown.extend(
        f"- `{row['scenario_id']}`: {row['quality']['quality_passed']}"
        for row in all_results
        if not row["quality"]["quality_passed"]
    )
    args.output.with_suffix(".md").write_text("\n".join(markdown) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "provider": args.provider, **quality_summary}, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("fake", "deepseek"), default="fake")
    parser.add_argument("--catalog", type=Path, default=PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json")
    parser.add_argument("--rubric", type=Path, default=RUBRIC_PATH)
    parser.add_argument("--scenario", action="append")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--timeout-seconds", type=float, default=60.0)
    parser.add_argument("--memory-mode", choices=("none", "remote"), default="none")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data" / "eval" / "strategy" / "p0_baseline.json")
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
