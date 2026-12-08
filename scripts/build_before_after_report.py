"""Build an explicit before/after report from two deterministic eval artifacts.

The two inputs are intentionally kept separate from the real DeepSeek report.
Because the historical baseline has 16 scenarios and the current catalog has
30, the report calculates a comparable overlap and labels token/cost as
unavailable when the source reports do not contain provider usage.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean
from typing import Any


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _summary(report: dict[str, Any], *, scenario_ids: set[str] | None = None) -> dict[str, Any]:
    rows = [
        row
        for row in report.get("results", [])
        if scenario_ids is None or row.get("scenario_id") in scenario_ids
    ]
    executed = [row for row in rows if row.get("evaluation_status") not in {"skipped_infrastructure", "not_implemented"}]
    latencies = [float(row["latency_ms"]) for row in executed if row.get("latency_ms") is not None]
    scores: dict[str, float] = {}
    keys = sorted({key for row in executed for key in (row.get("scores") or {})})
    for key in keys:
        values = [float(row["scores"][key]) for row in executed if key in (row.get("scores") or {})]
        if values:
            scores[key] = round(mean(values), 4)
    return {
        "scenario_count": len(rows),
        "executed": len(executed),
        "passed": sum(bool(row.get("passed")) for row in executed),
        "pass_rate": round(sum(bool(row.get("passed")) for row in executed) / len(executed), 4) if executed else 0.0,
        "average_latency_ms": round(mean(latencies), 3) if latencies else None,
        "average_scores": scores,
        "token_usage": "unavailable (Fake LLM report)",
        "cost": "unavailable (Fake LLM report; no provider pricing)",
    }


def build(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    before_ids = {str(row.get("scenario_id")) for row in before.get("results", [])}
    after_ids = {str(row.get("scenario_id")) for row in after.get("results", [])}
    overlap = before_ids & after_ids
    return {
        "report_type": "deterministic_before_after",
        "comparability": "partial_overlap",
        "interpretation": (
            "The historical baseline contains 16 scenarios and the current catalog 30; "
            "quality comparison is valid only on the shared scenario IDs. Token and cost "
            "are unavailable because both artifacts use Fake LLM."
        ),
        "before": _summary(before),
        "after": _summary(after),
        "shared_scenarios": sorted(overlap),
        "shared_before": _summary(before, scenario_ids=overlap),
        "shared_after": _summary(after, scenario_ids=overlap),
        "new_scenarios": sorted(after_ids - before_ids),
        "sources": {
            "before": "data/eval/current_baseline.json",
            "after": "data/eval/current_agent_report.json",
            "real_model_report": "data/eval/deepseek_full_current.json",
        },
    }


def _markdown(report: dict[str, Any]) -> str:
    def row(label: str, value: dict[str, Any]) -> str:
        return (
            f"| {label} | {value['scenario_count']} | {value['passed']}/{value['executed']} "
            f"({value['pass_rate']:.1%}) | {value['average_latency_ms']} | "
            f"{value['token_usage']} | {value['cost']} |"
        )

    return "\n".join(
        [
            "# Deterministic Before/After Evaluation",
            "",
            report["interpretation"],
            "",
            "| 阶段 | 场景数 | 通过 | 平均延迟 ms | Token | 成本 |",
            "|---|---:|---:|---:|---|---|",
            row("Before", report["before"]),
            row("After", report["after"]),
            row("Shared before", report["shared_before"]),
            row("Shared after", report["shared_after"]),
            "",
            f"共享场景：{len(report['shared_scenarios'])}；新增场景：{len(report['new_scenarios'])}。",
            "",
        ]
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--before", type=Path, default=Path("data/eval/current_baseline.json"))
    parser.add_argument("--after", type=Path, default=Path("data/eval/current_agent_report.json"))
    parser.add_argument("--output", type=Path, default=Path("data/eval/before_after_report.json"))
    parser.add_argument("--markdown-output", type=Path, default=Path("data/eval/before_after_report.md"))
    args = parser.parse_args()
    report = build(_read(args.before), _read(args.after))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.markdown_output.parent.mkdir(parents=True, exist_ok=True)
    args.markdown_output.write_text(_markdown(report), encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("comparability", "before", "after", "shared_before", "shared_after")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
