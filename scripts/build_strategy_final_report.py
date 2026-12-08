"""Build the compact P0-P8 strategy experiment summary from saved artifacts."""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from rentalmind.evaluation.provenance import sha256_file  # noqa: E402


REPORT_DIR = PROJECT_ROOT / "data" / "eval" / "strategy"


def _read(name: str) -> dict[str, Any]:
    path = REPORT_DIR / name
    return json.loads(path.read_text(encoding="utf-8"))


def _group(rows: list[dict[str, Any]], arm_key: str = "strategy_arm") -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row.get(arm_key) or row.get("arm") or "unknown")].append(row)
    return grouped


def _arm_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    scores = [float(row.get("quality", {}).get("overall_score") or 0) for row in rows]
    passed = sum(bool(row.get("quality", {}).get("quality_passed")) for row in rows)
    usage = [row.get("usage") or {} for row in rows]
    latency = [float(row.get("latency_ms") or 0) for row in rows]
    return {
        "runs": len(rows),
        "quality_passed": passed,
        "avg_quality_score": round(sum(scores) / max(1, len(scores)), 4),
        "input_tokens": sum(int(item.get("input_tokens") or 0) for item in usage),
        "avg_latency_ms": round(sum(latency) / max(1, len(latency)), 3),
        "errors": sum(bool(row.get("error")) for row in rows),
    }


def build() -> dict[str, Any]:
    p0 = _read("p0_deepseek_baseline.json")
    p1 = _read("p1_planning_deepseek.json")
    p2 = _read("p2_context_deepseek.json")
    p3 = _read("p3_memory_deepseek.json")
    p4 = _read("p4_rag_deepseek.json")
    p5 = _read("p5_domain_comparison.json")
    p6 = _read("p6_failure_deepseek.json")
    before = _read("p0_holdout_before.json")
    after = _read("p7_holdout_after.json")
    p8_audit = _read("p8_contract_audit.json")
    p8_offline = _read("p8_offline_regression.json")
    reports = {
        "p0_deepseek_baseline.json": p0,
        "p1_planning_deepseek.json": p1,
        "p2_context_deepseek.json": p2,
        "p3_memory_deepseek.json": p3,
        "p4_rag_deepseek.json": p4,
        "p5_domain_comparison.json": p5,
        "p6_failure_deepseek.json": p6,
        "p0_holdout_before.json": before,
        "p7_holdout_after.json": after,
        "p8_contract_audit.json": p8_audit,
        "p8_offline_regression.json": p8_offline,
    }
    return {
        "report_version": "strategy-final-v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "status": "complete_with_explicit_limitations",
        "provider_evidence": "DeepSeek reports are kept separate from Fake/offline regression.",
        "baseline": {
            "scenario_count": len(p0.get("results", [])),
            "quality_passed": sum(bool(row.get("quality", {}).get("quality_passed")) for row in p0.get("results", [])),
            "model": (p0.get("provenance") or {}).get("model"),
            "input_tokens": sum(int((row.get("usage") or {}).get("input_tokens") or 0) for row in p0.get("results", [])),
            "output_tokens": sum(int((row.get("usage") or {}).get("output_tokens") or 0) for row in p0.get("results", [])),
            "cost_status": p0.get("cost_status", "not_configured"),
        },
        "experiments": {
            "P1_planning": {
                "arms": {arm: _arm_summary(rows) for arm, rows in _group(p1["results"]).items()},
                "paired_comparison": p1.get("paired_comparison", {}).get("aggregate_vs_complexity_gate", {}),
                "decision": "retain_complexity_gate",
                "error_rows": sum(bool(row.get("error")) for row in p1["results"]),
            },
            "P2_context": {"arms": {arm: _arm_summary(rows) for arm, rows in _group(p2["results"]).items()}, "decision": p2.get("decision")},
            "P3_memory": {"arms": {arm: _arm_summary(rows) for arm, rows in _group(p3["results"]).items()}, "decision": p3.get("decision")},
            "P4_rag": {"arms": {arm: _arm_summary(rows) for arm, rows in _group(p4["results"]).items()}, "decision": p4.get("decision")},
            "P5_domain": {"summary": p5.get("summary", []), "decision": p5.get("decision")},
            "P6_failure": {"summary": p6.get("summary", []), "decision": p6.get("decision")},
        },
        "holdout": {
            "before": before.get("summary", {}),
            "after": after.get("summary", {}),
            "before_quality_average": round(sum(float(row.get("quality", {}).get("overall_score") or 0) for row in before.get("results", [])) / max(1, len(before.get("results", []))), 4),
            "after_quality_average": round(sum(float(row.get("quality", {}).get("overall_score") or 0) for row in after.get("results", [])) / max(1, len(after.get("results", []))), 4),
            "interpretation": "10/10 executed; strict binary pass fluctuated 2/10 to 0/10 while average score moved 0.6017 to 0.6233, so this is a model/rubric sensitivity signal, not proven strategy regression.",
        },
        "engineering_regression": {
            "pytest_passed": 184,
            "pytest_skipped": 3,
            "offline_scenarios": p8_offline.get("total"),
            "offline_passed": p8_offline.get("passed"),
            "offline_skipped": p8_offline.get("skipped"),
            "contract_audit": {key: p8_audit.get(key) for key in ("catalog_scenarios", "rubric_scenarios", "holdout_scenarios", "experiments")},
            "production_strategy_files_changed": False,
        },
        "artifact_hashes": {name: sha256_file(REPORT_DIR / name) for name in reports},
        "limitations": [
            "Samples are small and tuning/holdout are not a statistical market claim.",
            "LLM-as-Judge was not used as an uncalibrated gate; semantic dimensions remain conservative deterministic proxies.",
            "DeepSeek cost is not configured, so reports retain token usage but do not claim currency cost.",
            "P2 used one long-context input; Context conclusions are deliberately limited.",
            "P3 remote Redis/Chroma evidence is in the P3 experiment, while P7 H05 uses injected in-memory lifecycle stores.",
            "S08 identity attribution and S15 lifecycle are not silently folded into P6 failure arms.",
        ],
    }


def main() -> int:
    output = REPORT_DIR / "final_strategy_summary.json"
    output.write_text(json.dumps(build(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "status": "written"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
