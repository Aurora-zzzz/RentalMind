"""Dependency-free Prometheus exposition for the current snapshot."""

from __future__ import annotations

from typing import Any

from .metrics import MetricsSnapshot


def render_prometheus(snapshot: MetricsSnapshot) -> str:
    lines = [
        "# HELP rentalmind_runs_total Total projected Runtime runs",
        "# TYPE rentalmind_runs_total gauge",
        f"rentalmind_runs_total {snapshot.runs_total}",
        "# HELP rentalmind_runs_completed_total Completed Runtime runs",
        "# TYPE rentalmind_runs_completed_total gauge",
        f"rentalmind_runs_completed_total {snapshot.runs_completed}",
        "# HELP rentalmind_runs_failed_total Failed Runtime runs",
        "# TYPE rentalmind_runs_failed_total gauge",
        f"rentalmind_runs_failed_total {snapshot.runs_failed}",
        "# HELP rentalmind_runs_terminated_total Terminated Runtime runs",
        "# TYPE rentalmind_runs_terminated_total gauge",
        f"rentalmind_runs_terminated_total {snapshot.runs_terminated}",
        "# HELP rentalmind_runs_waiting_user_total Runs waiting for user input",
        "# TYPE rentalmind_runs_waiting_user_total gauge",
        f"rentalmind_runs_waiting_user_total {snapshot.runs_waiting_user}",
        "# HELP rentalmind_run_success_rate Runtime completion rate",
        "# TYPE rentalmind_run_success_rate gauge",
        f"rentalmind_run_success_rate {snapshot.success_rate}",
        "# HELP rentalmind_run_latency_ms Average Runtime latency in milliseconds",
        "# TYPE rentalmind_run_latency_ms gauge",
        f"rentalmind_run_latency_ms {snapshot.average_run_latency_ms}",
        "# HELP rentalmind_run_p95_latency_ms P95 active latency of terminal runs",
        "# TYPE rentalmind_run_p95_latency_ms gauge",
        f"rentalmind_run_p95_latency_ms {snapshot.p95_run_latency_ms}",
        "# HELP rentalmind_model_input_tokens_total Input tokens observed",
        "# TYPE rentalmind_model_input_tokens_total gauge",
        f"rentalmind_model_input_tokens_total {snapshot.input_tokens_total}",
        "# HELP rentalmind_model_output_tokens_total Output tokens observed",
        "# TYPE rentalmind_model_output_tokens_total gauge",
        f"rentalmind_model_output_tokens_total {snapshot.output_tokens_total}",
        "# HELP rentalmind_model_calls_total Model calls observed",
        "# TYPE rentalmind_model_calls_total gauge",
        f"rentalmind_model_calls_total {snapshot.model_calls_total}",
        "# HELP rentalmind_cost_pricing_configured Whether token pricing is configured",
        "# TYPE rentalmind_cost_pricing_configured gauge",
        f"rentalmind_cost_pricing_configured {1 if snapshot.cost_pricing_configured else 0}",
        "# HELP rentalmind_estimated_cost Estimated model cost; meaningful only when pricing is configured",
        "# TYPE rentalmind_estimated_cost gauge",
        f"rentalmind_estimated_cost {snapshot.estimated_cost}",
    ]
    lines += [
        "# TYPE rentalmind_tool_calls_total gauge",
        "# TYPE rentalmind_provider_calls_total gauge",
        "# TYPE rentalmind_provider_input_tokens_total gauge",
        "# TYPE rentalmind_provider_output_tokens_total gauge",
    ]
    for name, stats in snapshot.tool_stats.items():
        label = _label(name)
        lines.append(f'rentalmind_tool_calls_total{{tool="{label}"}} {stats["calls"]}')
        lines.append(f'rentalmind_tool_success_rate{{tool="{label}"}} {stats["success_rate"]}')
        lines.append(f'rentalmind_tool_latency_ms{{tool="{label}"}} {stats["average_latency_ms"]}')
    for name, stats in snapshot.provider_stats.items():
        label = _label(name)
        lines.append(f'rentalmind_provider_calls_total{{provider="{label}"}} {stats["calls"]}')
        lines.append(f'rentalmind_provider_input_tokens_total{{provider="{label}"}} {stats["input_tokens"]}')
        lines.append(f'rentalmind_provider_output_tokens_total{{provider="{label}"}} {stats["output_tokens"]}')
    return "\n".join(lines) + "\n"


def _label(value: Any) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


__all__ = ["render_prometheus"]
