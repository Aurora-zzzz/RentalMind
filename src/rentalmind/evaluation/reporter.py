"""JSON and Markdown report rendering."""

from __future__ import annotations

import json
from typing import Any

from .models import EvaluationReport


def report_as_json(report: EvaluationReport, *, indent: int = 2) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=indent)


def report_as_markdown(report: EvaluationReport) -> str:
    lines = [
        "# RentalMind Runtime Evaluation",
        "",
        f"- 通过：{report.passed}/{report.total - report.skipped}（{report.pass_rate:.1%}）；跳过：{report.skipped}",
        f"- 生成时间：{report.generated_at}",
        f"- 基线状态：{report.baseline_status}",
        "",
        "## 执行统计",
        "",
        "| 计数 | 值 |",
        "| --- | ---: |",
    ]
    lines.extend(
        f"| {name} | {value} |"
        for name, value in sorted(report.execution_statistics.items())
    )
    lines.extend([
        "## 平均指标",
        "",
        "| 指标 | 分数 |",
        "| --- | ---: |",
    ])
    lines.extend(f"| {name} | {value:.4f} |" for name, value in sorted(report.average_scores.items()))
    lines.extend(["", "## 场景结果", "", "| 场景 | 结果 | 工具 | 错误 |", "| --- | --- | --- | --- |"])
    for item in report.results:
        if item.evaluation_status in {"skipped_infrastructure", "not_implemented"}:
            status = "SKIP"
        else:
            status = "PASS" if item.passed else "FAIL"
        tools = ", ".join(item.actual_tools) or "-"
        error = item.error or "-"
        detail = error or item.skip_reason or "-"
        lines.append(f"| {item.scenario_id} | {status} | {tools} | {detail} |")
    if report.regressions:
        lines.extend(["", "## 回归", "", *[f"- {item}" for item in report.regressions]])
    return "\n".join(lines) + "\n"


__all__ = ["report_as_json", "report_as_markdown"]
