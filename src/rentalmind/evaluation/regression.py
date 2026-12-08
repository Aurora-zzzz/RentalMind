"""Baseline comparison for evaluation reports."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .models import EvaluationReport


def compare_reports(
    current: EvaluationReport | Mapping[str, Any],
    baseline: EvaluationReport | Mapping[str, Any],
    *,
    tolerance: float = 0.02,
) -> dict[str, Any]:
    """Return metric and scenario regressions without mutating either report."""

    current_data = current.to_dict() if isinstance(current, EvaluationReport) else dict(current)
    baseline_data = baseline.to_dict() if isinstance(baseline, EvaluationReport) else dict(baseline)
    regressions: list[str] = []
    metric_delta: dict[str, float] = {}
    current_scores = dict(current_data.get("average_scores") or {})
    baseline_scores = dict(baseline_data.get("average_scores") or {})
    for name in sorted(set(current_scores) | set(baseline_scores)):
        if name not in current_scores or name not in baseline_scores:
            continue
        delta = round(float(current_scores[name]) - float(baseline_scores[name]), 4)
        metric_delta[name] = delta
        if delta < -abs(tolerance):
            regressions.append(f"metric:{name}")

    baseline_results = {str(item.get("scenario_id")): item for item in baseline_data.get("results", ()) if isinstance(item, Mapping)}
    for item in current_data.get("results", ()):
        if not isinstance(item, Mapping):
            continue
        scenario_id = str(item.get("scenario_id"))
        before = baseline_results.get(scenario_id)
        if before and before.get("passed") is True and item.get("passed") is False:
            regressions.append(f"scenario:{scenario_id}")
    return {
        "regressed": bool(regressions),
        "regressions": regressions,
        "metric_delta": metric_delta,
        "tolerance": tolerance,
    }


__all__ = ["compare_reports"]
