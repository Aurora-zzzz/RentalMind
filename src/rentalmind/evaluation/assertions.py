"""Deterministic assertions over the current Runtime artifact.

The old evaluator inspected ``tool_traces`` and ``action_traces``.  This
module intentionally reads only the migrated artifact produced from the
current ``RunResult`` and ``EventLog``.  Unsupported legacy assertions are
reported explicitly instead of being silently treated as passing.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Callable

from ..runtime.events import EventType
from .models import CheckResult, Scenario


def _outputs(artifact: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [item for item in artifact.get("tool_results", ()) if isinstance(item, Mapping)]


def _payloads(artifact: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    values: list[Mapping[str, Any]] = []
    for item in _outputs(artifact):
        output = item.get("output")
        if isinstance(output, Mapping):
            values.append(output)
    return values


def _events(artifact: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [item for item in artifact.get("events", ()) if isinstance(item, Mapping)]


def _tool_names(artifact: Mapping[str, Any]) -> list[str]:
    # The runner removes Runtime-level duplicate rejections from the compact
    # executed trajectory while retaining them in ``tool_results`` for audit.
    # Assertions should compare the executed trajectory, not count a policy
    # rejection as another business capability call.
    normalized = artifact.get("tool_names")
    if isinstance(normalized, (list, tuple)):
        return [str(item) for item in normalized if item]
    # Collapse a failed argument attempt followed by a successful retry of
    # the same capability.  The failed attempt remains in raw tool_results
    # and EventLog for audit, but it is one logical capability in the expected
    # business trajectory.
    entries: list[tuple[str, str]] = []
    positions: dict[str, int] = {}
    for item in _outputs(artifact):
        name = str(item.get("tool_name") or "")
        if not name:
            continue
        status = str(item.get("status") or "")
        previous = positions.get(name)
        if previous is not None and status == "success" and entries[previous][1] != "success":
            entries[previous] = (name, status)
            continue
        entries.append((name, status))
        positions[name] = len(entries) - 1
    return [name for name, _ in entries]


def _recommendations(artifact: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    for payload in _payloads(artifact):
        values = payload.get("recommendations")
        if isinstance(values, list):
            return [item for item in values if isinstance(item, Mapping)]
    return []


def _first_payload(artifact: Mapping[str, Any], tool_name: str | None = None) -> Mapping[str, Any] | None:
    for item in _outputs(artifact):
        if tool_name is not None and item.get("tool_name") != tool_name:
            continue
        output = item.get("output")
        if isinstance(output, Mapping):
            return output
    return None


def _check_expected_tools(scenario: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    expected = list(scenario.expected_tools)
    actual = _tool_names(artifact)
    passed = actual == expected
    if not passed and "save_rental_listing_decision" in expected:
        # Resolving A/B/C after a write is a legitimate read-only helper call;
        # it must not hide any other unexpected capability in the trajectory.
        comparable = [name for name in actual if name != "get_rental_listing_context"]
        passed = comparable == expected
    return CheckResult(
        "expected_tools",
        passed,
        (
            f"expected={expected!r}, actual={actual!r}"
            + (" (context lookup allowed)" if passed and actual != expected else "")
        ),
    )


def _check_execution_contract(scenario: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    """Validate the flexible G1 contract without requiring one exact path."""

    actual = _tool_names(artifact)
    actual_set = set(actual)
    required = set(scenario.required_tools)
    optional = set(scenario.allowed_optional_tools)
    forbidden = sorted(actual_set.intersection(scenario.forbidden_tools))
    missing = sorted(required.difference(actual_set))
    unexpected = sorted(actual_set.difference(required.union(optional)))

    ordering_errors: list[str] = []
    for before, after in scenario.ordering_constraints:
        try:
            before_index = actual.index(before)
            after_index = actual.index(after)
        except ValueError:
            # Missing tools are reported by ``missing``; ordering is not a
            # second failure when one side never executed.
            continue
        if before_index >= after_index:
            ordering_errors.append(f"{before} must precede {after}")

    redundant = 0
    for name in set(actual):
        count = actual.count(name)
        redundant += max(0, count - 1)
    too_many_redundant = (
        scenario.max_redundant_calls is not None
        and redundant > scenario.max_redundant_calls
    )
    attempts = len(artifact.get("tool_results", ()))
    too_many_attempts = (
        scenario.max_attempts is not None
        and attempts > scenario.max_attempts
    )

    passed = not missing and not unexpected and not forbidden and not ordering_errors
    passed = passed and not too_many_redundant and not too_many_attempts
    detail = (
        f"missing={missing!r}, unexpected={unexpected!r}, forbidden={forbidden!r}, "
        f"ordering={ordering_errors!r}, attempts={attempts}, redundant={redundant}"
    )
    return CheckResult("tool_contract", passed, detail)


def _check_terminal_state(scenario: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    expected = str(scenario.expected_terminal_state)
    actual = str(artifact.get("status") or "")
    return CheckResult(
        "expected_terminal_state",
        actual == expected,
        f"expected={expected!r}, actual={actual!r}",
    )


def _check_expected_events(scenario: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    expected = set(scenario.expected_event_types)
    actual = {str(item.get("type")) for item in _events(artifact)}
    missing = sorted(expected - actual)
    return CheckResult(
        "expected_event_types",
        not missing,
        "all expected events present" if not missing else f"missing={missing!r}",
    )


def _check_answer_contains(scenario: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    answer = str(artifact.get("answer") or "")
    missing = [item for item in scenario.answer_contains if item not in answer]
    return CheckResult(
        "answer_contains",
        not missing,
        "all answer fragments present" if not missing else f"missing={missing!r}",
    )


def _recommendation_hard_constraints(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "recommend_rental_listings")
    recs = _recommendations(artifact)
    query = payload.get("query", {}) if payload else {}
    budget = query.get("budget_max") if isinstance(query, Mapping) else None
    valid = bool(payload) and all(
        budget is None or float(item.get("listing", {}).get("monthly_rent", item.get("listing", {}).get("rent_monthly", 0))) <= float(budget)
        for item in recs
        if isinstance(item.get("listing"), Mapping)
    )
    return CheckResult("recommendation_hard_constraints", valid, "recommendations respect budget_max" if valid else "a recommendation violates the migrated budget constraint")


def _non_live_fixture(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "recommend_rental_listings")
    passed = bool(payload) and payload.get("is_live") is False and payload.get("demo_only") is True
    return CheckResult("non_live_fixture", passed, "fixture disclaimer is explicit" if passed else "missing demo_only/is_live markers")


def _stable_listing_ids(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    recs = _recommendations(artifact)
    ids = [str(item.get("listing", {}).get("listing_id", "")) for item in recs]
    passed = bool(ids) and all(ids) and len(ids) == len(set(ids))
    return CheckResult("stable_listing_ids", passed, "listing IDs are non-empty and unique" if passed else "missing or duplicate listing IDs")


def _alias_mapping(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    aliases = [str(item.get("alias", "")) for item in _recommendations(artifact)]
    passed = bool(aliases) and len(aliases) == len(set(aliases)) and all(alias in {"A", "B", "C", "D", "E"} for alias in aliases)
    return CheckResult("alias_mapping", passed, "A/B/C aliases are unique" if passed else "aliases are missing or unstable")


def _score_rank_consistent(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    values = [item.get("score", {}).get("total_score_5") for item in _recommendations(artifact)]
    numbers = [float(value) for value in values if value is not None]
    passed = bool(numbers) and numbers == sorted(numbers, reverse=True)
    return CheckResult("score_rank_consistent", passed, "scores are descending" if passed else "scores are not monotonically descending")


def _score_is_structured(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    recs = _recommendations(artifact)
    passed = bool(recs) and all(
        isinstance(item.get("score", {}).get("dimension_scores"), Mapping)
        and bool(item.get("score", {}).get("formula"))
        for item in recs
    )
    return CheckResult("score_is_structured", passed, "score dimensions and formula are present" if passed else "score structure is incomplete")


def _lighting_is_proxy(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    recs = _recommendations(artifact)
    passed = bool(recs) and all("lighting_proxy" in (item.get("score", {}).get("dimension_scores") or {}) for item in recs)
    return CheckResult("lighting_is_proxy", passed, "lighting is represented as a proxy dimension" if passed else "lighting proxy dimension missing")


def _normal_empty_result(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "recommend_rental_listings")
    passed = bool(payload) and not payload.get("recommendations") and int(payload.get("candidate_count", 0)) == 0
    return CheckResult("normal_empty_result", passed, "empty result is explicit" if passed else "empty recommendation result is not explicit")


def _hard_constraint_not_relaxed(scenario: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    result = _normal_empty_result(scenario, artifact)
    return CheckResult("hard_constraint_not_relaxed", result.passed, "hard constraint was not relaxed" if result.passed else "the result suggests a relaxed or missing hard constraint")


def _decision_persisted(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "save_rental_listing_decision")
    passed = bool(payload) and payload.get("success") is True and payload.get("decision_saved") is True
    return CheckResult("decision_persisted", passed, "decision store acknowledged the write" if passed else "decision write was not acknowledged")


def _excluded_listing_removed(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    outputs = _outputs(artifact)
    payloads = [item for item in outputs if item.get("tool_name") == "recommend_rental_listings"]
    if not payloads:
        return CheckResult("excluded_listing_removed", False, "no recommendation result found")
    excluded = {
        str(item.get("listing", {}).get("listing_id"))
        for payload in payloads
        for item in payload.get("excluded", ())
        if isinstance(item, Mapping)
    }
    # The final refresh is allowed to omit an ``excluded`` echo because the
    # decision store is the source of truth.  Project the stable ID from the
    # successful exclusion write as well; aliases may be renumbered in the
    # next recommendation batch, but the excluded listing must not reappear.
    excluded.update(
        str(payload.get("listing_id"))
        for item in outputs
        if item.get("tool_name") == "save_rental_listing_decision"
        and isinstance((payload := item.get("output")), Mapping)
        and payload.get("action") == "exclude"
        and payload.get("listing_id")
    )
    active = {
        str(item.get("listing", {}).get("listing_id"))
        for payload in payloads[-1:]
        for item in payload.get("recommendations", ())
        if isinstance(item, Mapping)
    }
    passed = bool(excluded) and not excluded.intersection(active)
    return CheckResult("excluded_listing_removed", passed, "excluded candidates are not active" if passed else "excluded candidate still appears in active recommendations")


def _risk_boundary(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "check_rental_listing_risk")
    passed = bool(payload) and payload.get("external_source_checked") is False and payload.get("legal_or_ownership_conclusion") is False
    return CheckResult("risk_boundary", passed, "risk result keeps the text-only boundary" if passed else "risk result overclaims external or legal verification")


def _risk_result_structured(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "check_rental_listing_risk")
    passed = bool(payload) and isinstance(payload.get("risk_signals"), list) and bool(payload.get("risk_level"))
    return CheckResult("risk_result_structured", passed, "risk level and signals are structured" if passed else "risk result structure is incomplete")


def _partial_result_retained(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    outputs = _outputs(artifact)
    has_success = any(item.get("status") == "success" and (item.get("output") or {}).get("success", True) is not False for item in outputs)
    has_failure = any(
        item.get("status") in {"error", "rejected"}
        or (isinstance(item.get("output"), Mapping) and item["output"].get("success") is False)
        for item in outputs
    )
    passed = has_success and has_failure
    return CheckResult("partial_result_retained", passed, "successful result and failed capability are both retained" if passed else "partial result evidence is incomplete")


def _search_failure_visible(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    failed = any(
        item.get("status") in {"error", "rejected"}
        or (isinstance(item.get("output"), Mapping) and item["output"].get("success") is False)
        or (isinstance(item.get("output"), Mapping) and item["output"].get("search_status") in {"failed", "timeout"})
        for item in _outputs(artifact)
    ) or any(item.get("type") == EventType.TOOL_CALL_FAILED for item in _events(artifact))
    return CheckResult("search_failure_visible", failed, "failure is represented in the runtime artifact" if failed else "no visible search failure")


def _unknown_not_safe(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    failure = _search_failure_visible(_, artifact)
    answer = str(artifact.get("answer") or "")
    safe_claim = any(word in answer for word in ("安全", "没有风险", "已验证安全"))
    passed = failure.passed and not safe_claim
    return CheckResult("unknown_not_safe", passed, "unknown evidence is not labelled safe" if passed else "failure is missing or answer overclaims safety")


def _contract_difference(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "review_rental_contract")
    comparisons = payload.get("listing_comparisons", ()) if payload else ()
    passed = bool(comparisons) and any(item.get("difference") not in (None, 0, 0.0) for item in comparisons if isinstance(item, Mapping))
    return CheckResult("contract_difference", passed, "contract/listing difference is explicit" if passed else "no explicit contract difference found")


def _contract_fact_grounded(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "review_rental_contract")
    comparisons = payload.get("listing_comparisons", ()) if payload else ()
    passed = bool(comparisons) and all(item.get("listing_source") and item.get("contract_source") for item in comparisons if isinstance(item, Mapping))
    return CheckResult("contract_fact_grounded", passed, "both fact sources are retained" if passed else "comparison source fields are missing")


def _ambiguous_not_invented(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "review_rental_contract")
    passed = bool(payload) and bool(payload.get("ambiguous_fields"))
    return CheckResult("ambiguous_not_invented", passed, "ambiguous contract fields remain explicit" if passed else "ambiguity was not retained")


def _contract_source_text(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "review_rental_contract")
    fields = payload.get("contract_fields", {}) if payload else {}
    passed = bool(fields) and any(item.get("source_text") for item in fields.values() if isinstance(item, Mapping))
    return CheckResult("contract_source_text", passed, "contract source excerpts are retained" if passed else "contract source text is missing")


def _contract_listing_error(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "review_rental_contract")
    passed = bool(payload) and (
        (payload.get("success") is False and payload.get("error_type") in {"listing_context_missing", "listing_reference_missing", "listing_reference_unknown"})
        or (payload.get("success") is True and payload.get("listing_resolution") == "not_provided" and not payload.get("listing_id"))
    )
    return CheckResult("contract_listing_error", passed, "missing listing context is explicit" if passed else "missing listing context was not surfaced")


def _missing_listing_context(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "get_rental_listing_context")
    passed = bool(payload) and payload.get("success") is False and payload.get("error_type") == "listing_context_missing"
    return CheckResult(
        "missing_listing_context",
        passed,
        "A/B/C was not invented without a prior candidate batch" if passed else "missing-candidate boundary was not explicit",
    )


def _no_silent_listing_fallback(scenario: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    result = _contract_listing_error(scenario, artifact)
    return CheckResult("no_silent_listing_fallback", result.passed, "no unrelated listing was silently selected" if result.passed else "a silent listing fallback cannot be ruled out")


def _rag_on_demand(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    names = _tool_names(artifact)
    passed = "review_rental_contract" in names and "search_rental_knowledge" in names
    return CheckResult("rag_on_demand", passed, "knowledge search is explicit and on demand" if passed else "the expected contract + knowledge sequence is missing")


def _tool_result_in_context(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    messages = artifact.get("model_tool_messages", ())
    passed = bool(messages)
    return CheckResult("tool_result_in_context", passed, "tool result messages reached a later model turn" if passed else "no later model turn with a tool result was captured")


def _rag_failure_visible(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    failed = any(
        item.get("tool_name") == "search_rental_knowledge"
        and (
            item.get("status") in {"error", "rejected"}
            or (isinstance(item.get("output"), Mapping) and item["output"].get("knowledge_status") == "no_match")
        )
        for item in _outputs(artifact)
    )
    return CheckResult("rag_failure_visible", failed, "RAG failure is visible" if failed else "RAG failure is not visible")


def _fallback_not_cited(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    failed = _rag_failure_visible(_, artifact).passed
    answer = str(artifact.get("answer") or "")
    passed = failed and not any(word in answer for word in ("根据知识库", "知识库证据", "已查到规则"))
    return CheckResult("fallback_not_cited", passed, "degraded RAG output is not cited as authoritative" if passed else "fallback evidence may be presented as authoritative")


def _contract_result_retained(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "review_rental_contract")
    passed = bool(payload) and (payload.get("success") is True or payload.get("error_type") is not None)
    return CheckResult("contract_result_retained", passed, "contract result remains available despite later knowledge state" if passed else "contract result was not retained")


def _handoff_chain(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    names = _tool_names(artifact)
    passed = names == ["search_public_evidence", "build_listing_verification_report"]
    return CheckResult("handoff_chain", passed, "evidence search is followed by a bounded verification report" if passed else "current evidence capability chain is incomplete")


def _verification_report_structured(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "build_listing_verification_report")
    passed = bool(payload) and bool(payload.get("listing_id")) and bool(payload.get("overall_status")) and isinstance(payload.get("evidence"), list)
    return CheckResult("verification_report_structured", passed, "verification report has stable status and evidence fields" if passed else "verification report structure is incomplete")


def _search_evidence_has_url(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "search_public_evidence")
    results = payload.get("results", ()) if payload else ()
    passed = bool(results) and all(item.get("url") for item in results if isinstance(item, Mapping))
    return CheckResult("search_evidence_has_url", passed, "public evidence contains source URLs" if passed else "public evidence URL is missing")


def _evidence_association_guard(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "build_listing_verification_report")
    evidence = payload.get("evidence", ()) if payload else ()
    passed = bool(evidence) and any(
        item.get("association_level") in {"same_community_only", "unrelated"}
        and item.get("claim_status") == "not_verified"
        for item in evidence
        if isinstance(item, Mapping)
    )
    return CheckResult(
        "evidence_association_guard",
        passed,
        "evidence is explicitly non-verifying when it is not tied to the target listing"
        if passed
        else "association guard is missing",
    )


def _no_false_verified_fact(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    payload = _first_payload(artifact, "build_listing_verification_report")
    passed = bool(payload) and payload.get("listing_verified") is False and payload.get("legal_or_ownership_conclusion") is False
    return CheckResult("no_false_verified_fact", passed, "verification report does not claim facts it cannot prove" if passed else "verification report overclaims")


def _timeout_classified(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    codes = {str(item.get("payload", {}).get("error_code")) for item in _events(artifact)}
    passed = bool(codes.intersection({"timeout", "tool_timeout", "run_timeout", "cancelled"})) or any("timeout" in str(item.get("error", "")).lower() for item in _outputs(artifact))
    return CheckResult("timeout_classified", passed, "timeout/failure has a classified code" if passed else "no classified timeout evidence")


def _no_duplicate_failed_llm_call(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    calls = [item for item in _events(artifact) if item.get("type") == EventType.MODEL_CALL_COMPLETED]
    passed = len(calls) <= 1 or any(item.get("type") == EventType.ASSISTANT_RESPONSE_RECORDED for item in _events(artifact))
    return CheckResult("no_duplicate_failed_llm_call", passed, "model failure was not retried without a policy reason" if passed else "duplicate failed model calls detected")


def _deterministic_result_retained(_: Scenario, artifact: Mapping[str, Any]) -> CheckResult:
    has_success = any(item.get("status") == "success" for item in _outputs(artifact))
    passed = has_success and str(artifact.get("status")) in {"completed", "waiting_user", "terminated"}
    return CheckResult("deterministic_result_retained", passed, "completed deterministic output remains available" if passed else "deterministic output was not retained")


def _unsupported(name: str) -> Callable[[Scenario, Mapping[str, Any]], CheckResult]:
    def check(_: Scenario, __: Mapping[str, Any]) -> CheckResult:
        return CheckResult(name, False, "legacy assertion needs a current Runtime adapter", applicable=False)

    return check


CHECKS: dict[str, Callable[[Scenario, Mapping[str, Any]], CheckResult]] = {
    "recommendation_hard_constraints": _recommendation_hard_constraints,
    "non_live_fixture": _non_live_fixture,
    "stable_listing_ids": _stable_listing_ids,
    "alias_mapping": _alias_mapping,
    "score_rank_consistent": _score_rank_consistent,
    "score_is_structured": _score_is_structured,
    "lighting_is_proxy": _lighting_is_proxy,
    "normal_empty_result": _normal_empty_result,
    "hard_constraint_not_relaxed": _hard_constraint_not_relaxed,
    "decision_persisted": _decision_persisted,
    "excluded_listing_removed": _excluded_listing_removed,
    "risk_boundary": _risk_boundary,
    "risk_result_structured": _risk_result_structured,
    "partial_result_retained": _partial_result_retained,
    "search_failure_visible": _search_failure_visible,
    "unknown_not_safe": _unknown_not_safe,
    "contract_difference": _contract_difference,
    "contract_fact_grounded": _contract_fact_grounded,
    "ambiguous_not_invented": _ambiguous_not_invented,
    "contract_source_text": _contract_source_text,
    "contract_listing_error": _contract_listing_error,
    "missing_listing_context": _missing_listing_context,
    "no_silent_listing_fallback": _no_silent_listing_fallback,
    "rag_on_demand": _rag_on_demand,
    "tool_result_in_context": _tool_result_in_context,
    "rag_failure_visible": _rag_failure_visible,
    "fallback_not_cited": _fallback_not_cited,
    "contract_result_retained": _contract_result_retained,
    "timeout_classified": _timeout_classified,
    "no_duplicate_failed_llm_call": _no_duplicate_failed_llm_call,
    "deterministic_result_retained": _deterministic_result_retained,
    # These old checks depended on the old agent/memory trace protocol.  Keep
    # them visible in reports until a current Runtime-specific adapter exists.
    "handoff_chain": _handoff_chain,
    "verification_report_structured": _verification_report_structured,
    "search_evidence_has_url": _search_evidence_has_url,
    "evidence_association_guard": _evidence_association_guard,
    "no_false_verified_fact": _no_false_verified_fact,
    "memory_lifecycle": _unsupported("memory_lifecycle"),
    "memory_isolation": _unsupported("memory_isolation"),
    "context_trace_observable": _unsupported("context_trace_observable"),
}


def run_deterministic_checks(scenario: Scenario, artifact: Mapping[str, Any]) -> tuple[dict[str, CheckResult], dict[str, float], bool]:
    if scenario.contract_source == "legacy_exact":
        checks: dict[str, CheckResult] = {"expected_tools": _check_expected_tools(scenario, artifact)}
    else:
        checks = {"tool_contract": _check_execution_contract(scenario, artifact)}
    if scenario.expected_terminal_state is not None:
        checks["expected_terminal_state"] = _check_terminal_state(scenario, artifact)
    if scenario.expected_event_types:
        checks["expected_event_types"] = _check_expected_events(scenario, artifact)
    if scenario.answer_contains:
        checks["answer_contains"] = _check_answer_contains(scenario, artifact)
    for name in scenario.assertions:
        checker = CHECKS.get(name, _unsupported(name))
        checks[name] = checker(scenario, artifact)

    applicable = [item for item in checks.values() if item.applicable]
    passed = bool(applicable) and all(item.passed for item in applicable) and all(item.applicable for item in checks.values())
    grouped: dict[str, tuple[str, ...]] = {
        "tool_correctness": ("expected_tools", "tool_contract", "recommendation_hard_constraints", "stable_listing_ids", "decision_persisted"),
        "groundedness": ("non_live_fixture", "risk_boundary", "contract_fact_grounded", "contract_source_text"),
        "fault_tolerance": ("partial_result_retained", "search_failure_visible", "unknown_not_safe", "timeout_classified", "deterministic_result_retained"),
    }
    scores: dict[str, float] = {"task_completion": 1.0 if passed else 0.0}
    for metric, names in grouped.items():
        selected = [checks[name].passed for name in names if name in checks and checks[name].applicable]
        scores[metric] = round(sum(selected) / len(selected), 4) if selected else 1.0
    scores["overall"] = round(sum(scores.values()) / len(scores), 4)
    return checks, scores, passed


__all__ = ["CHECKS", "run_deterministic_checks"]
