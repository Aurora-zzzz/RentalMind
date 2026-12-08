"""Run a small repeated real-model stability panel.

Each repetition receives a fresh user/session identity so a pass cannot be
caused by Memory or EventLog leakage from an earlier repetition.  The script
reuses the canonical real-model factory and evaluator; it only adds the
aggregation needed for the G10 stability gate.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from run_deepseek_eval import _factory  # noqa: E402
from rentalmind.evaluation.legacy import load_agent_scenarios  # noqa: E402
from rentalmind.evaluation.reporter import report_as_markdown  # noqa: E402
from rentalmind.evaluation.runner import RuntimeScenarioRunner  # noqa: E402
from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter  # noqa: E402
from rentalmind.runtime.state import RunLimits  # noqa: E402


DEFAULT_PANEL = (
    "S01_recommend_budget_lighting",
    "S04_exclude_listing",
    "S06_text_risk_boundary",
    "S13_contract_rag_on_demand",
    "S21_contract_after_recommendation",
    "S24_same_name_evidence_guard",
    "S26_independent_multi_intent",
    "S28_search_then_recommend",
)


async def run(args: argparse.Namespace) -> int:
    catalog = {item.scenario_id: item for item in load_agent_scenarios(args.catalog)}
    missing = [item for item in args.scenario if item not in catalog]
    if missing:
        raise SystemExit(f"unknown stability scenario(s): {', '.join(missing)}")

    expanded = []
    for scenario_id in args.scenario:
        source = catalog[scenario_id]
        for repetition in range(1, args.repetitions + 1):
            expanded.append(
                replace(
                    source,
                    scenario_id=f"{scenario_id}__r{repetition}",
                    user_id=f"g10-{scenario_id}-r{repetition}-user",
                    session_id=f"g10-{scenario_id}-r{repetition}-session",
                )
            )

    runner = RuntimeScenarioRunner(
        lambda scenario: _factory(scenario, memory_mode=args.memory_mode),
        run_limits_factory=lambda _scenario: RunLimits(run_timeout_seconds=60.0),
    )
    report = await runner.evaluate(expanded)

    by_base: dict[str, list[dict[str, object]]] = {}
    for result in report.results:
        base_id = str(result.scenario_id).rsplit("__r", 1)[0]
        by_base.setdefault(base_id, []).append(result.to_dict())
    aggregates = {}
    for base_id, results in by_base.items():
        passed = sum(1 for item in results if item.get("passed"))
        latencies = [float(item.get("latency_ms") or 0.0) for item in results]
        aggregates[base_id] = {
            "repetitions": len(results),
            "passed": passed,
            "pass_rate": round(passed / len(results), 4) if results else 0.0,
            "average_latency_ms": round(sum(latencies) / len(latencies), 3) if latencies else 0.0,
            "max_latency_ms": round(max(latencies), 3) if latencies else 0.0,
        }

    payload = report.to_dict()
    payload.update(
        {
            "evaluation_kind": "real_model_stability",
            "provider": "deepseek",
            "model": DeepSeekAnthropicAdapter.from_env(dotenv_path=PROJECT_ROOT / ".env").config.model,
            "memory_mode": args.memory_mode,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "cost_status": "not_configured",
            "repetitions_per_scenario": args.repetitions,
            "panel": list(args.scenario),
            "aggregates": aggregates,
            "runtime_limits": {"run_timeout_seconds": 60.0},
        }
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    markdown = (
        "# DeepSeek Stability Panel\n\n"
        f"- provider: `deepseek`\n- model: `{payload['model']}`\n"
        f"- repetitions: `{args.repetitions}` per scenario\n"
        f"- memory_mode: `{args.memory_mode}`\n"
        f"- cost_status: `not_configured`\n\n"
        f"- 通过：{report.passed}/{report.total}（{report.pass_rate:.1%}）\n\n"
        "## 场景聚合\n\n"
        "| 场景 | 重复次数 | 通过 | 通过率 | 平均延迟(ms) | 最大延迟(ms) |\n"
        "|---|---:|---:|---:|---:|---:|\n"
    )
    for base_id in args.scenario:
        item = aggregates[base_id]
        markdown += (
            f"| {base_id} | {item['repetitions']} | {item['passed']} | "
            f"{item['pass_rate']:.1%} | {item['average_latency_ms']:.1f} | "
            f"{item['max_latency_ms']:.1f} |\n"
        )
    markdown += "\n## 每次运行\n\n" + report_as_markdown(report)
    args.output.with_suffix(".md").write_text(markdown, encoding="utf-8")
    print(
        json.dumps(
            {
                "total": report.total,
                "passed": report.passed,
                "pass_rate": report.pass_rate,
                "output": str(args.output),
            },
            ensure_ascii=False,
        )
    )
    return 0 if report.passed == report.total else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json")
    parser.add_argument("--scenario", action="append", dest="scenario", default=None)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--memory-mode", choices=("none", "remote"), default="none")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data" / "eval" / "deepseek_g10_stability_20261026.json")
    parsed = parser.parse_args()
    parsed.scenario = tuple(parsed.scenario or DEFAULT_PANEL)
    raise SystemExit(asyncio.run(run(parsed)))
