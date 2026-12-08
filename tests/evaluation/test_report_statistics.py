from __future__ import annotations

from rentalmind.evaluation.models import EvaluationReport, ScenarioResult


def test_report_projects_model_tool_failure_and_recovery_counters() -> None:
    report = EvaluationReport.from_results(
        [
            ScenarioResult(
                scenario_id="S",
                name="S",
                passed=False,
                scores={"overall": 0.0},
                checks={},
                requested_tool_names=("search", "search", "search"),
                tool_results=(
                    {"tool_name": "search", "status": "rejected", "error": {"code": "invalid_arguments"}},
                    {"tool_name": "search", "status": "error", "error": {"code": "timeout"}},
                    {"tool_name": "search", "status": "success", "output": {"success": True}},
                    {"tool_name": "search", "status": "rejected", "error": {"code": "duplicate_tool_call"}},
                ),
                event_types=("ModelTurnStarted", "ModelCallCompleted"),
            )
        ]
    )

    assert report.execution_statistics == {
        "model_requests": 1,
        "model_calls_completed": 1,
        "tool_requests": 3,
        "tool_executed": 2,
        "tool_successes": 1,
        "parameter_validation_rejections": 1,
        "tool_execution_failures": 1,
        "provider_failures": 0,
        "corrected_successes": 1,
        "duplicate_rejections": 1,
        "timeouts": 1,
        "budget_rejections": 0,
    }
