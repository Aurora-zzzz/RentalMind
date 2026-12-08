"""Small, provider-neutral models used by the evaluation pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class Scenario:
    """One reproducible interaction contract.

    ``input.turns`` is kept as a list of user messages.  A scenario can be
    executed against the Fake LLM or a real provider, while assertions always
    inspect the canonical Runtime result and Event Log.
    """

    scenario_id: str
    name: str
    turns: tuple[str, ...]
    user_id: str = "eval-user"
    session_id: str = "eval-session"
    expected_tools: tuple[str, ...] = ()
    assertions: tuple[str, ...] = ()
    expected_event_types: tuple[str, ...] = ()
    answer_contains: tuple[str, ...] = ()
    failure_reason: str = ""
    mode: str = "fake"
    metadata: dict[str, Any] = field(default_factory=dict)
    # G1 execution contract.  ``expected_tools`` remains the historical
    # exact-trajectory assertion; the fields below let a scenario describe a
    # valid set of trajectories without weakening the legacy catalog.
    required_tools: tuple[str, ...] = ()
    allowed_optional_tools: tuple[str, ...] = ()
    forbidden_tools: tuple[str, ...] = ()
    ordering_constraints: tuple[tuple[str, str], ...] = ()
    max_attempts: int | None = None
    max_redundant_calls: int | None = None
    expected_terminal_state: str | None = None
    fault_injection: dict[str, Any] = field(default_factory=dict)
    contract_source: str = "legacy_exact"

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "Scenario":
        scenario_id = str(value.get("id") or value.get("scenario_id") or "").strip()
        if not scenario_id:
            raise ValueError("scenario id must not be empty")
        raw_input = value.get("input") if isinstance(value.get("input"), Mapping) else {}
        raw_turns = raw_input.get("turns") if isinstance(raw_input, Mapping) else None
        if isinstance(raw_turns, (list, tuple)):
            turns = tuple(str(item) for item in raw_turns if str(item).strip())
        else:
            message = raw_input.get("message", value.get("message", ""))
            turns = (str(message),) if str(message).strip() else ()
        if not turns:
            raise ValueError(f"scenario {scenario_id} has no user turn")
        initial = value.get("initial_state") if isinstance(value.get("initial_state"), Mapping) else {}
        expected_tools = tuple(str(item) for item in value.get("expected_tools", ()) or ())
        contract = value.get("execution_contract")
        if not isinstance(contract, Mapping):
            contract = value.get("contract") if isinstance(value.get("contract"), Mapping) else {}

        def _strings(name: str, fallback: tuple[str, ...] = ()) -> tuple[str, ...]:
            raw = contract.get(name, value.get(name, fallback))
            if isinstance(raw, str):
                return (raw,)
            if isinstance(raw, (list, tuple)):
                return tuple(str(item) for item in raw if str(item).strip())
            return fallback

        def _ordering() -> tuple[tuple[str, str], ...]:
            raw = contract.get("ordering_constraints", value.get("ordering_constraints", ()))
            pairs: list[tuple[str, str]] = []
            if isinstance(raw, Mapping):
                raw = raw.items()
            if isinstance(raw, (list, tuple)):
                for item in raw:
                    if isinstance(item, Mapping):
                        before = item.get("before")
                        after = item.get("after")
                        if before and after:
                            pairs.append((str(before), str(after)))
                    elif isinstance(item, (list, tuple)) and len(item) == 2:
                        pairs.append((str(item[0]), str(item[1])))
            return tuple(pairs)

        required_tools = _strings("required_tools", expected_tools)
        optional_tools = _strings("allowed_optional_tools")
        forbidden_tools = _strings("forbidden_tools")
        max_attempts_raw = contract.get("max_attempts", value.get("max_attempts"))
        max_redundant_raw = contract.get("max_redundant_calls", value.get("max_redundant_calls"))
        terminal = contract.get("expected_terminal_state", value.get("expected_terminal_state"))
        injection = contract.get("fault_injection", value.get("fault_injection", {}))
        if not isinstance(injection, Mapping):
            injection = {}
        event_types = value.get("expected_event_types", value.get("expected_events", ()))
        answer_contains = value.get("answer_contains", ())
        return cls(
            scenario_id=scenario_id,
            name=str(value.get("name") or scenario_id),
            turns=turns,
            user_id=str(initial.get("user_id") or value.get("user_id") or "eval-user"),
            session_id=str(initial.get("session_id") or initial.get("conv_id") or value.get("session_id") or "eval-session"),
            expected_tools=expected_tools,
            assertions=tuple(str(item) for item in value.get("assertions", ()) or ()),
            expected_event_types=tuple(str(item) for item in event_types or ()),
            answer_contains=tuple(str(item) for item in answer_contains or ()),
            failure_reason=str(value.get("failure_reason") or ""),
            mode=str(value.get("mode") or "fake"),
            required_tools=required_tools,
            allowed_optional_tools=optional_tools,
            forbidden_tools=forbidden_tools,
            ordering_constraints=_ordering(),
            max_attempts=int(max_attempts_raw) if max_attempts_raw is not None else None,
            max_redundant_calls=int(max_redundant_raw) if max_redundant_raw is not None else None,
            expected_terminal_state=str(terminal) if terminal else None,
            fault_injection=dict(injection),
            contract_source=str(contract.get("source") or value.get("contract_source") or "legacy_exact"),
            metadata={
                key: item
                for key, item in value.items()
                if key not in {"id", "scenario_id", "name", "input", "initial_state", "expected_tools", "assertions", "expected_event_types", "expected_events", "answer_contains", "failure_reason", "mode", "required_tools", "allowed_optional_tools", "forbidden_tools", "ordering_constraints", "max_attempts", "max_redundant_calls", "expected_terminal_state", "fault_injection", "contract", "execution_contract", "contract_source"}
            },
        )

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["id"] = result.pop("scenario_id")
        result["input"] = {"turns": list(self.turns)}
        result["initial_state"] = {"user_id": self.user_id, "session_id": self.session_id}
        result["expected_tools"] = list(self.expected_tools)
        result["execution_contract"] = {
            "required_tools": list(self.required_tools),
            "allowed_optional_tools": list(self.allowed_optional_tools),
            "forbidden_tools": list(self.forbidden_tools),
            "ordering_constraints": [
                {"before": before, "after": after}
                for before, after in self.ordering_constraints
            ],
            "max_attempts": self.max_attempts,
            "max_redundant_calls": self.max_redundant_calls,
            "expected_terminal_state": self.expected_terminal_state,
            "fault_injection": dict(self.fault_injection),
            "source": self.contract_source,
        }
        result["assertions"] = list(self.assertions)
        result["expected_event_types"] = list(self.expected_event_types)
        result["answer_contains"] = list(self.answer_contains)
        return result


@dataclass(frozen=True, slots=True)
class CheckResult:
    name: str
    passed: bool
    detail: str
    applicable: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ScenarioResult:
    scenario_id: str
    name: str
    passed: bool
    scores: dict[str, float]
    checks: dict[str, CheckResult]
    actual_tools: tuple[str, ...] = ()
    # Keep the executed and requested trajectories in the persisted report.
    # ``actual_tools`` is intentionally compact for the Markdown table; these
    # fields let a reviewer audit rejected/failed calls and the event chain
    # without reopening the process-local EventLog.
    requested_tool_names: tuple[str, ...] = ()
    tool_results: tuple[dict[str, Any], ...] = ()
    event_types: tuple[str, ...] = ()
    status: str | None = None
    answer: str | None = None
    run_id: str | None = None
    latency_ms: float = 0.0
    error: str | None = None
    # ``completed`` means the scenario actually ran.  Infrastructure-backed
    # cases may be explicitly skipped without being misreported as a product
    # failure; ``not_implemented`` remains useful for a deliberate catalog
    # placeholder.
    evaluation_status: str = "completed"
    skip_reason: str | None = None
    # Provider-neutral usage projected from ModelCallCompleted and compaction
    # events.  Older reports may omit this field and are therefore historical.
    usage: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "name": self.name,
            "passed": self.passed,
            "scores": dict(self.scores),
            "checks": {key: value.to_dict() for key, value in self.checks.items()},
            "actual_tools": list(self.actual_tools),
            "requested_tool_names": list(self.requested_tool_names),
            "tool_results": [dict(item) for item in self.tool_results],
            "event_types": list(self.event_types),
            "status": self.status,
            "answer": self.answer,
            "run_id": self.run_id,
            "latency_ms": self.latency_ms,
            "error": self.error,
            "evaluation_status": self.evaluation_status,
            "skip_reason": self.skip_reason,
            "usage": dict(self.usage),
        }


@dataclass(frozen=True, slots=True)
class EvaluationReport:
    generated_at: str
    total: int
    passed: int
    pass_rate: float
    average_scores: dict[str, float]
    results: tuple[ScenarioResult, ...]
    regressions: tuple[str, ...] = ()
    baseline_status: str = "not_established"
    skipped: int = 0
    execution_statistics: dict[str, int] = field(default_factory=dict)

    @classmethod
    def from_results(
        cls,
        results: list[ScenarioResult],
        *,
        regressions: tuple[str, ...] = (),
        baseline_status: str = "not_established",
    ) -> "EvaluationReport":
        total = len(results)
        skipped = sum(
            1
            for item in results
            if item.evaluation_status in {"skipped_infrastructure", "not_implemented"}
        )
        passed = sum(1 for item in results if item.passed and item.evaluation_status == "completed")
        executed = total - skipped
        metric_values: dict[str, list[float]] = {}
        for result in results:
            for name, value in result.scores.items():
                metric_values.setdefault(name, []).append(float(value))
        averages = {
            name: round(sum(values) / len(values), 4)
            for name, values in metric_values.items()
            if values
        }
        statistics = _execution_statistics(results)
        return cls(
            generated_at=datetime.now(timezone.utc).isoformat(),
            total=total,
            passed=passed,
            pass_rate=round(passed / executed, 4) if executed else 0.0,
            average_scores=averages,
            results=tuple(results),
            regressions=regressions,
            baseline_status=baseline_status,
            skipped=skipped,
            execution_statistics=statistics,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "total": self.total,
            "passed": self.passed,
            "pass_rate": self.pass_rate,
            "skipped": self.skipped,
            "average_scores": dict(self.average_scores),
            "results": [item.to_dict() for item in self.results],
            "regressions": list(self.regressions),
            "baseline_status": self.baseline_status,
            "execution_statistics": dict(self.execution_statistics),
        }


def _execution_statistics(results: list[ScenarioResult]) -> dict[str, int]:
    """Project comparable counters from persisted scenario artifacts."""

    counts = {
        "model_requests": 0,
        "model_calls_completed": 0,
        "tool_requests": 0,
        "tool_executed": 0,
        "tool_successes": 0,
        "parameter_validation_rejections": 0,
        "tool_execution_failures": 0,
        "provider_failures": 0,
        "corrected_successes": 0,
        "duplicate_rejections": 0,
        "timeouts": 0,
        "budget_rejections": 0,
    }
    for result in results:
        counts["model_requests"] += sum(
            1 for event_type in result.event_types if event_type == "ModelTurnStarted"
        )
        counts["model_calls_completed"] += sum(
            1 for event_type in result.event_types if event_type == "ModelCallCompleted"
        )
        counts["tool_requests"] += len(result.requested_tool_names)
        seen_failed_names: set[str] = set()
        for item in result.tool_results:
            name = str(item.get("tool_name") or "")
            status = str(item.get("status") or "")
            error = item.get("error") if isinstance(item.get("error"), Mapping) else {}
            code = str(error.get("code") or "")
            output = item.get("output") if isinstance(item.get("output"), Mapping) else {}
            if status in {"success", "error"}:
                counts["tool_executed"] += 1
            if status == "success" and output.get("success", True) is not False:
                counts["tool_successes"] += 1
                if name in seen_failed_names:
                    counts["corrected_successes"] += 1
            if status == "rejected" and code == "invalid_arguments":
                counts["parameter_validation_rejections"] += 1
            if status == "rejected" and code == "duplicate_tool_call":
                counts["duplicate_rejections"] += 1
            if code in {"timeout", "tool_timeout", "run_timeout", "cancelled"}:
                counts["timeouts"] += 1
            if code in {"budget_exceeded", "retry_budget_exceeded"}:
                counts["budget_rejections"] += 1
            if status == "error":
                counts["tool_execution_failures"] += 1
                seen_failed_names.add(name)
            if output.get("success") is False:
                counts["provider_failures"] += 1
    return counts


__all__ = ["CheckResult", "EvaluationReport", "Scenario", "ScenarioResult"]
