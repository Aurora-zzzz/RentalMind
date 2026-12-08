"""Classify real-evaluation failures without pretending to know their root cause.

This is a triage report for G1.  It uses only persisted checks, status and
errors.  Every candidate category remains explicitly marked for source review
until a maintainer confirms the root cause from the Runtime and Fixture.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


CHECK_GROUPS = {
    "tool_contract_or_selection": {"expected_tools", "tool_contract"},
    "memory_or_identity": {"memory_lifecycle", "memory_isolation", "stable_listing_ids", "alias_mapping", "excluded_listing_removed"},
    "domain_fact_or_fixture": {"contract_difference", "contract_fact_grounded", "ambiguous_not_invented", "contract_source_text", "contract_listing_error", "no_silent_listing_fallback"},
    "rag_or_evidence": {"rag_on_demand", "rag_failure_visible", "fallback_not_cited", "contract_result_retained", "handoff_chain", "verification_report_structured", "search_evidence_has_url", "evidence_association_guard", "no_false_verified_fact"},
    "resilience_or_fault_injection": {"partial_result_retained", "search_failure_visible", "unknown_not_safe", "timeout_classified", "deterministic_result_retained", "no_duplicate_failed_llm_call"},
    "security_or_groundedness": {"risk_boundary", "risk_result_structured", "groundedness"},
}


def classify(result: dict[str, object]) -> dict[str, object]:
    checks = result.get("checks") if isinstance(result.get("checks"), dict) else {}
    failed_checks = sorted(
        str(name)
        for name, value in checks.items()
        if isinstance(value, dict) and value.get("applicable", True) and not value.get("passed", False)
    )
    candidates: list[str] = []
    for category, names in CHECK_GROUPS.items():
        if names.intersection(failed_checks):
            candidates.append(category)
    error = str(result.get("error") or "")
    status = str(result.get("status") or "")
    if status != "completed" or "timeout" in error.lower() or "deadline" in error.lower():
        candidates.append("runtime_or_infrastructure")
    if not candidates:
        candidates.append("model_behavior_or_unclassified")
    return {
        "scenario_id": result.get("scenario_id"),
        "status": status,
        "error": result.get("error"),
        "failed_checks": failed_checks,
        "candidate_categories": sorted(set(candidates)),
        "classification_status": "needs_source_review",
        "evidence_rule": "derived only from persisted status/error/checks; not a confirmed root cause",
    }


def build_report(source: Path) -> dict[str, object]:
    payload = json.loads(source.read_text(encoding="utf-8"))
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list):
        raise ValueError("evaluation report must contain a results list")
    rows = [classify(item) for item in results if isinstance(item, dict) and not item.get("passed", False)]
    return {
        "source_report": str(source),
        "provider": payload.get("provider"),
        "model": payload.get("model"),
        "total": payload.get("total"),
        "passed": payload.get("passed"),
        "failed_count": len(rows),
        "classification_mode": "conservative_triage",
        "results": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(args.source)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"failed_count": report["failed_count"], "output": str(args.output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
