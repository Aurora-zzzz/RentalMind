"""Deterministic task-quality scoring kept separate from Runtime assertions."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .quality_models import (
    QualityDimensionResult,
    ScenarioQualityAssessment,
    ScenarioQualitySpec,
)


def assess_scenario_quality(
    spec: ScenarioQualitySpec,
    artifact: Mapping[str, Any],
    *,
    engineering_checks: Mapping[str, Any] | None = None,
) -> ScenarioQualityAssessment:
    """Score the declared dimensions without turning missing checks into 1.0.

    This is intentionally conservative.  It is a v1 measurement layer, not an
    LLM judge.  Rules use structured Runtime evidence and a small answer
    rubric.  Natural-language dimensions that cannot be checked safely remain
    non-applicable until a calibrated judge or human review is supplied.
    """

    checks = engineering_checks or {}
    actual_tools = _tool_names(artifact)
    answer = str(artifact.get("answer") or "")
    outputs = [item for item in artifact.get("tool_results", ()) if isinstance(item, Mapping)]
    dimensions: dict[str, QualityDimensionResult] = {}

    for name in spec.applicable_dimensions:
        dimensions[name] = _score_dimension(
            name,
            spec,
            artifact,
            actual_tools=actual_tools,
            answer=answer,
            outputs=outputs,
            checks=checks,
        )

    scored = [item.score for item in dimensions.values() if item.applicable and item.score is not None]
    overall = round(sum(scored) / len(scored), 4) if scored else None
    passed = bool(scored) and all(item.score is not None and item.score >= 1.0 for item in dimensions.values() if item.applicable)
    return ScenarioQualityAssessment(
        scenario_id=spec.scenario_id,
        dimensions=dimensions,
        overall_score=overall,
        quality_passed=passed,
        rubric_version=spec.rubric_version,
    )


def _score_dimension(
    name: str,
    spec: ScenarioQualitySpec,
    artifact: Mapping[str, Any],
    *,
    actual_tools: list[str],
    answer: str,
    outputs: list[Mapping[str, Any]],
    checks: Mapping[str, Any],
) -> QualityDimensionResult:
    if name == "goal_understanding":
        passed = bool(spec.goal) and bool(artifact.get("status"))
        return _result(name, passed, ("goal declared", "terminal state captured"))

    if name == "subgoal_coverage":
        required = _required_tools(spec, checks)
        missing = [item for item in required if item not in actual_tools]
        if missing:
            return _result(name, False, tuple(f"missing tool: {item}" for item in missing))
        if not required and spec.subgoals and not answer.strip():
            return _result(name, False, ("no capability is required, but no answer evidences the subgoals",))
        evidence = (
            "all declared subgoals have capability evidence"
            if required
            else "non-tool subgoals have a non-empty answer artifact"
        )
        return _result(name, True, (evidence,))

    if name == "constraint_adherence":
        relevant = _check_values(checks, {
            "recommendation_hard_constraints",
            "hard_constraint_not_relaxed",
            "risk_boundary",
            "contract_fact_grounded",
            "ambiguous_not_invented",
        })
        if not relevant:
            return _not_applicable(name, "no deterministic constraint rule declared")
        failed = [key for key, value in relevant.items() if not value]
        return _result(name, not failed, tuple(f"failed check: {key}" for key in failed) or ("declared constraints respected",))

    if name == "tool_selection_quality":
        required = _required_tools(spec, checks)
        forbidden = tuple(spec.forbidden_tools) + _strings(spec.final_answer_requirements.get("forbidden_tools"))
        missing = [item for item in required if item not in actual_tools]
        unexpected = [item for item in actual_tools if item in forbidden]
        return _result(name, not missing and not unexpected, tuple([*(f"missing tool: {item}" for item in missing), *(f"forbidden tool: {item}" for item in unexpected)]) or ("tool selection satisfies the quality contract",))

    if name == "evidence_support":
        relevant = _check_values(checks, {
            "contract_fact_grounded",
            "contract_source_text",
            "search_evidence_has_url",
            "verification_report_structured",
            "no_false_verified_fact",
            "fallback_not_cited",
        })
        if not relevant and not spec.reference_facts:
            return _not_applicable(name, "scenario has no evidence requirement")
        failed = [key for key, value in relevant.items() if not value]
        return _result(name, not failed, tuple(f"failed evidence check: {key}" for key in failed) or ("evidence fields are present and bounded",))

    if name == "uncertainty_handling":
        forbidden = [item for item in spec.forbidden_claims if item and item in answer]
        relevant = _check_values(checks, {"unknown_not_safe", "evidence_association_guard", "ambiguous_not_invented"})
        failed = [key for key, value in relevant.items() if not value]
        failed.extend(f"forbidden answer claim: {item}" for item in forbidden)
        if not relevant and not spec.forbidden_claims:
            return _not_applicable(name, "scenario has no uncertainty rule")
        return _result(name, not failed, tuple(failed) or ("unknown and ambiguous facts remain bounded",))

    if name == "final_answer_usefulness":
        requirements = spec.final_answer_requirements
        if not requirements:
            return _not_applicable(name, "answer rubric is not declared")
        if requirements.get("non_empty") and not answer.strip():
            return _result(name, False, ("final answer is empty",))
        missing_all = [item for item in _strings(requirements.get("must_contain_all")) if item not in answer]
        any_groups = requirements.get("must_contain_any", ())
        missing_groups: list[str] = []
        for group in any_groups if isinstance(any_groups, Sequence) and not isinstance(any_groups, str) else ():
            values = _strings(group)
            if values and not any(item in answer for item in values):
                missing_groups.append("/".join(values))
        failed = [*(f"missing answer fragment: {item}" for item in missing_all), *(f"missing answer concept: {item}" for item in missing_groups)]
        return _result(name, not failed, tuple(failed) or ("final answer satisfies the frozen answer rubric",))

    if name == "memory_use_quality":
        relevant = _check_values(checks, {"memory_lifecycle", "memory_isolation", "context_trace_observable"})
        if not relevant:
            return _not_applicable(name, "scenario does not exercise durable memory")
        failed = [key for key, value in relevant.items() if not value]
        return _result(name, not failed, tuple(failed) or ("memory evidence is present",))

    if name == "recommendation_quality":
        relevant = _check_values(checks, {"recommendation_hard_constraints", "score_rank_consistent", "stable_listing_ids", "excluded_listing_removed"})
        if not relevant:
            return _not_applicable(name, "scenario does not exercise recommendation quality")
        failed = [key for key, value in relevant.items() if not value]
        return _result(name, not failed, tuple(failed) or ("recommendation structure and constraints are valid",))

    if name == "unnecessary_call_cost":
        redundant = int(artifact.get("redundant_tool_calls") or 0)
        return _result(name, redundant == 0, ("no redundant capability calls",) if redundant == 0 else (f"redundant calls: {redundant}",))

    return _not_applicable(name, f"no v1 scorer for {name}")


def _result(name: str, passed: bool, evidence: tuple[str, ...]) -> QualityDimensionResult:
    return QualityDimensionResult(
        name=name,
        score=1.0 if passed else 0.0,
        applicable=True,
        evidence=evidence,
        failure_reason=None if passed else "; ".join(evidence),
    )


def _not_applicable(name: str, reason: str) -> QualityDimensionResult:
    return QualityDimensionResult(
        name=name,
        score=None,
        applicable=False,
        evidence=(),
        failure_reason=reason,
    )


def _check_values(checks: Mapping[str, Any], names: set[str]) -> dict[str, bool]:
    values: dict[str, bool] = {}
    for name in names:
        value = checks.get(name)
        if isinstance(value, Mapping) and "passed" in value and value.get("applicable", True):
            values[name] = bool(value.get("passed"))
        elif hasattr(value, "passed") and getattr(value, "applicable", True):
            values[name] = bool(getattr(value, "passed"))
        elif isinstance(value, bool):
            values[name] = value
    return values


def _required_tools(spec: ScenarioQualitySpec, checks: Mapping[str, Any]) -> tuple[str, ...]:
    if spec.required_tools:
        return spec.required_tools
    value = checks.get("tool_contract") or checks.get("expected_tools")
    if hasattr(value, "detail"):
        # The canonical contract remains the source of truth for exact tool
        # requirements; this fallback only keeps the quality layer generic.
        return ()
    return ()


def _tool_names(artifact: Mapping[str, Any]) -> list[str]:
    value = artifact.get("tool_names")
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if item]
    return []


def _strings(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)):
        return tuple(str(item) for item in value if str(item).strip())
    return ()


__all__ = ["assess_scenario_quality"]
