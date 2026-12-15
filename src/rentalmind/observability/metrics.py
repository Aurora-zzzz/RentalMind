"""Aggregated online metrics derived from projected Runtime events."""

from __future__ import annotations

import statistics
from math import ceil
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Mapping

from .trace import RunTrace, TraceProjector


@dataclass(frozen=True, slots=True)
class Alert:
    severity: str
    metric: str
    message: str
    value: float
    threshold: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class Suggestion:
    title: str
    detail: str
    action: str
    priority: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class MetricsSnapshot:
    runs_total: int
    runs_completed: int
    runs_failed: int
    runs_terminated: int
    runs_waiting_user: int
    success_rate: float
    average_run_latency_ms: float
    model_calls_total: int
    input_tokens_total: int
    output_tokens_total: int
    estimated_cost: float
    p95_run_latency_ms: float = 0.0
    cost_pricing_configured: bool = False
    tool_stats: dict[str, dict[str, Any]] = field(default_factory=dict)
    provider_stats: dict[str, dict[str, Any]] = field(default_factory=dict)
    purpose_stats: dict[str, dict[str, Any]] = field(default_factory=dict)
    alerts: tuple[Alert, ...] = ()
    suggestions: tuple[Suggestion, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "runs_total": self.runs_total,
            "runs_completed": self.runs_completed,
            "runs_failed": self.runs_failed,
            "runs_terminated": self.runs_terminated,
            "runs_waiting_user": self.runs_waiting_user,
            "success_rate": self.success_rate,
            "average_run_latency_ms": self.average_run_latency_ms,
            "p95_run_latency_ms": self.p95_run_latency_ms,
            "model_calls_total": self.model_calls_total,
            "input_tokens_total": self.input_tokens_total,
            "output_tokens_total": self.output_tokens_total,
            "estimated_cost": self.estimated_cost,
            "cost_pricing_configured": self.cost_pricing_configured,
            "tool_stats": self.tool_stats,
            "provider_stats": self.provider_stats, "purpose_stats": self.purpose_stats,
            "alerts": [item.to_dict() for item in self.alerts],
            "suggestions": [item.to_dict() for item in self.suggestions],
        }


class AnomalyDetector:
    """Small sliding-window z-score detector retained from the old monitor."""

    def __init__(self, window: int = 30, sensitivity: float = 2.5) -> None:
        self.window = max(4, int(window))
        self.sensitivity = float(sensitivity)
        self._history: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=self.window))

    def record(self, metric: str, value: float) -> dict[str, Any] | None:
        values = self._history[metric]
        values.append(float(value))
        if len(values) < max(4, self.window // 2):
            return None
        stdev = statistics.stdev(values)
        if stdev == 0:
            return None
        mean = statistics.mean(values)
        z_score = abs(float(value) - mean) / stdev
        if z_score <= self.sensitivity:
            return None
        return {"metric": metric, "value": value, "mean": mean, "z_score": round(z_score, 2)}


class MetricsAggregator:
    """Build a snapshot from EventLog traces without maintaining run state."""

    RUN_THRESHOLDS = {"success_rate": (0.90, "error", "less_than"), "average_run_latency_ms": (60000.0, "warning", "greater_than")}
    TOOL_THRESHOLDS = {"success_rate": (0.95, "warning", "less_than"), "average_latency_ms": (5000.0, "error", "greater_than")}

    def __init__(self, *, cost_calculator: Any | None = None, average_run_latency_threshold_ms: float = 60000.0) -> None:
        self.projector = TraceProjector()
        self.average_run_latency_threshold_ms = average_run_latency_threshold_ms
        self.cost_calculator = cost_calculator
        self._traces: dict[str, RunTrace] = {}
        self._detector = AnomalyDetector()

    def observe(self, events: Iterable[Any]) -> RunTrace:
        trace = self.projector.project(events)
        self._traces[trace.run_id] = trace
        return trace

    def observe_event_log(self, event_log: Any) -> int:
        count = 0
        for run_id in event_log.run_ids():
            events = event_log.for_run(run_id)
            if events:
                self.observe(events)
                count += 1
        return count

    def traces(self) -> tuple[RunTrace, ...]:
        return tuple(self._traces.values())

    def snapshot(self) -> MetricsSnapshot:
        traces = self.traces()
        total = len(traces)
        completed = sum(item.status == "completed" for item in traces)
        failed = sum(item.status == "failed" for item in traces)
        terminated = sum(item.status == "terminated" for item in traces)
        waiting = sum(item.status == "waiting_user" for item in traces)
        latencies = sorted(item.duration_ms for item in traces if item.status in {"completed", "failed", "terminated"})
        tool_buckets: dict[str, list[Any]] = defaultdict(list)
        provider_buckets: dict[str, list[Any]] = defaultdict(list)
        purpose_buckets = defaultdict(list)
        model_calls = input_tokens = output_tokens = 0
        estimated_cost = 0.0
        cost_pricing_configured = bool(
            self.cost_calculator is not None
            and getattr(self.cost_calculator, "configured", True)
        )
        for trace in traces:
            model_calls += len(trace.model_spans)
            input_tokens += trace.total_input_tokens
            output_tokens += trace.total_output_tokens
            if self.cost_calculator is not None:
                estimated_cost += float(self.cost_calculator.trace_cost(trace))
            for span in trace.tool_spans:
                tool_buckets[span.tool_name].append(span)
            for span in trace.model_spans:
                provider_buckets[span.provider or "unknown"].append(span)
                purpose_buckets[span.kind].append(span)
        tool_stats = {
            name: {
                "calls": len(values),
                "successes": sum(item.status == "success" for item in values),
                "failures": sum(item.status == "failed" for item in values),
                "rejections": sum(item.status == "rejected" for item in values),
                "success_rate": round(sum(item.status == "success" for item in values) / len(values), 4),
                "average_latency_ms": round(sum(item.duration_ms for item in values) / len(values), 3),
            }
            for name, values in sorted(tool_buckets.items())
        }
        provider_stats = model_usage(provider_buckets)
        purpose_stats = model_usage(purpose_buckets)
        terminal = completed + failed + terminated
        success_rate = completed / terminal if terminal else 0.0
        average_latency = sum(latencies) / len(latencies) if latencies else 0.0
        alerts = self._alerts(success_rate, average_latency, tool_stats, terminal)
        return MetricsSnapshot(
            runs_total=total,
            runs_completed=completed,
            runs_failed=failed,
            runs_terminated=terminated,
            runs_waiting_user=waiting,
            success_rate=round(success_rate, 4),
            average_run_latency_ms=round(average_latency, 3),
            p95_run_latency_ms=round(latencies[ceil(.95 * len(latencies)) - 1], 3) if latencies else 0.0,
            model_calls_total=model_calls,
            input_tokens_total=input_tokens,
            output_tokens_total=output_tokens,
            estimated_cost=round(estimated_cost, 8),
            cost_pricing_configured=cost_pricing_configured,
            tool_stats=tool_stats,
            provider_stats=provider_stats, purpose_stats=purpose_stats,
            alerts=alerts,
            suggestions=self._suggestions(tool_stats),
        )

    def _alerts(self, success_rate: float, average_latency: float, tool_stats: Mapping[str, Mapping[str, Any]], terminal: int) -> tuple[Alert, ...]:
        alerts: list[Alert] = []
        if success_rate < self.RUN_THRESHOLDS["success_rate"][0] and terminal:
            alerts.append(Alert("error", "success_rate", "Runtime success rate is below 90%", success_rate, 0.90))
        threshold = self.average_run_latency_threshold_ms
        if average_latency > threshold:
            alerts.append(Alert("warning", "average_run_latency_ms",
                                f"Runtime average latency is above {threshold / 1000:g} seconds",
                                average_latency, threshold))
        for name, values in tool_stats.items():
            if values["success_rate"] < 0.95:
                alerts.append(Alert("warning", f"tool_success_rate:{name}", "Tool success rate is below 95%", values["success_rate"], 0.95))
            if values["average_latency_ms"] > 5000:
                alerts.append(Alert("error", f"tool_average_latency_ms:{name}", "Tool latency is above 5 seconds", values["average_latency_ms"], 5000.0))
        return tuple(alerts)

    @staticmethod
    def _suggestions(tool_stats: Mapping[str, Mapping[str, Any]]) -> tuple[Suggestion, ...]:
        values: list[Suggestion] = []
        for name, stats in tool_stats.items():
            if stats["failures"] >= 3:
                values.append(Suggestion(f"工具 {name} 连续/累计失败较多", f"失败 {stats['failures']} 次，成功率 {stats['success_rate']:.1%}", "检查依赖、超时和降级策略", 9))
        return tuple(sorted(values, key=lambda item: -item.priority))


__all__ = ["Alert", "AnomalyDetector", "MetricsAggregator", "MetricsSnapshot", "Suggestion"]


def model_usage(buckets):
    return {name: {"calls": len(spans), "input_tokens": sum(span.input_tokens for span in spans),
                   "output_tokens": sum(span.output_tokens for span in spans)}
            for name, spans in sorted(buckets.items())}
