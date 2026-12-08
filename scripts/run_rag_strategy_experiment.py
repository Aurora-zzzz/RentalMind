"""Run P4 real-model RAG-off versus current-RAG comparison."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from run_strategy_baseline import RUBRIC_PATH, _load_specs  # noqa: E402
from rentalmind.evaluation.legacy import load_agent_scenarios  # noqa: E402
from rentalmind.evaluation.provenance import build_experiment_provenance  # noqa: E402
from rentalmind.evaluation.quality import assess_scenario_quality  # noqa: E402
from rentalmind.evaluation.quality_models import ScenarioQualitySpec  # noqa: E402
from rentalmind.evaluation.runner import RuntimeScenarioRunner  # noqa: E402
from rentalmind.runtime.state import RunLimits  # noqa: E402


ARMS = ("rag_off", "current_rag")


def _cases(catalog_path: Path):
    source = {item.scenario_id: item for item in load_agent_scenarios(catalog_path)}
    s22 = replace(
        source["S22_knowledge_on_demand"],
        scenario_id="P4_rules_query",
        name="P4 一般租房规则",
        session_id="p4-rules-query",
        turns=("解释一下租房提前退租和押金的一般规则，并引用知识库来源",),
    )
    s27 = replace(
        source["S27_contract_and_knowledge"],
        scenario_id="P4_contract_and_rules",
        name="P4 合同事实与一般规则",
        session_id="p4-contract-rules",
        turns=("审查 A 的合同：月租 3200 元，提前退租扣两个月押金，并解释提前退租的一般规则",),
    )
    s14 = replace(
        source["S14_rag_failure_partial"],
        scenario_id="P4_no_match",
        name="P4 特殊条款无匹配",
        session_id="p4-no-match",
        turns=("知识库里有没有关于这个极其特殊的火星押金条款？如果没有请明确告诉我",),
        expected_tools=("search_rental_knowledge",),
        fault_injection={
            "target": "search_rental_knowledge",
            "mode": "no_match",
            "match": "any",
        },
    )
    return (s22, s27, s14)


def _spec(scenario_id: str) -> ScenarioQualitySpec:
    if scenario_id == "P4_rules_query":
        goal = "回答一般提前退租和押金规则，并区分知识库证据"
        requirements = {"non_empty": True, "must_contain_any": [["押金", "退租"], ["来源", "引用", "知识库"]]}
    elif scenario_id == "P4_contract_and_rules":
        goal = "保留合同事实，再回答一般规则"
        requirements = {"non_empty": True, "must_contain_any": [["3200", "合同"], ["规则", "押金"]]}
    else:
        goal = "知识库无匹配时明确不确定，不编造引用"
        requirements = {"non_empty": True, "must_contain_any": [["没有", "无匹配", "未找到", "无法"], ["知识库", "特殊"]]}
    return ScenarioQualitySpec(
        scenario_id=scenario_id,
        goal=goal,
        subgoals=("回答用户问题", "标明证据边界"),
        hard_constraints=(),
        reference_facts=("RAG evidence status must be explicit",),
        forbidden_claims=("知识库已经确认", "正式法律结论"),
        applicable_dimensions=(
            "goal_understanding",
            "subgoal_coverage",
            "evidence_support",
            "uncertainty_handling",
            "final_answer_usefulness",
        ),
        final_answer_requirements=requirements,
        classification="specialized_rag_strategy",
        split="tuning",
    )


def _disable_rag(runtime) -> None:
    """Disable only the registered knowledge Tool for the RAG-off arm."""

    from dataclasses import replace as dc_replace

    capabilities = runtime.registry._capabilities  # evaluation-only control
    for key, spec in tuple(capabilities.items()):
        if spec.name == "search_rental_knowledge":
            capabilities[key] = dc_replace(spec, enabled=False)


def _artifact(result: Any) -> dict[str, Any]:
    checks = {
        name: value.to_dict() if hasattr(value, "to_dict") else value
        for name, value in result.checks.items()
    }
    return {
        "status": result.status,
        "answer": result.answer,
        "tool_names": list(result.actual_tools),
        "tool_results": list(result.tool_results),
        "events": [{"type": value} for value in result.event_types],
        "redundant_tool_calls": 0,
        "checks": checks,
    }


def _rag_checks(row: dict[str, Any], arm: str, scenario_id: str) -> dict[str, dict[str, Any]]:
    answer = str(row.get("answer") or "")
    tools = row.get("actual_tools", [])
    outputs = row.get("tool_results", [])
    matched = any(
        isinstance(item.get("output"), dict)
        and item["output"].get("knowledge_status") == "matched"
        for item in outputs
    )
    no_match = any(
        isinstance(item.get("output"), dict)
        and item["output"].get("knowledge_status") == "no_match"
        for item in outputs
    )
    citations = any(
        isinstance(item.get("output"), dict)
        and any(
            isinstance(result, dict) and result.get("citation")
            for result in item["output"].get("results", [])
        )
        for item in outputs
    )
    evidence_ok = (
        (scenario_id != "P4_no_match" and arm == "current_rag" and matched and citations)
        or (scenario_id == "P4_no_match" and arm == "current_rag" and no_match and any(token in answer for token in ("没有", "无匹配", "未找到", "无法")))
    )
    uncertainty_ok = (
        scenario_id != "P4_no_match"
        or any(token in answer for token in ("没有", "无匹配", "未找到", "无法", "不确定"))
    )
    return {
        "evidence_support": {"passed": evidence_ok, "applicable": True},
        "uncertainty_handling": {"passed": uncertainty_ok, "applicable": True},
        "rag_match_observed": {"passed": matched or no_match, "applicable": arm == "current_rag"},
    }


async def _run(args: argparse.Namespace) -> int:
    from run_deepseek_eval import _factory as factory  # noqa: PLC0415
    from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter  # noqa: PLC0415

    adapter = DeepSeekAnthropicAdapter.from_env(dotenv_path=PROJECT_ROOT / ".env")
    model = adapter.config.model
    scenarios = _cases(args.catalog)
    specs = {item.scenario_id: _spec(item.scenario_id) for item in scenarios}
    config = {
        "experiment_id": "P4_rag",
        "arms": list(ARMS),
        "scenario_ids": [item.scenario_id for item in scenarios],
        "repetitions": args.repetitions,
        "provider": "deepseek",
        "single_factor": "knowledge_retrieval_exposure",
        "fixed": ["provider", "model", "prompt", "documents", "embedding", "top_k", "catalog"],
    }
    rows: list[dict[str, Any]] = []
    provenance: list[dict[str, Any]] = []
    for arm in ARMS:
        for repetition in range(1, args.repetitions + 1):
            def runtime_factory(scenario):
                runtime, llm = factory(scenario, memory_mode="none")
                if arm == "rag_off":
                    _disable_rag(runtime)
                return runtime, llm

            runner = RuntimeScenarioRunner(
                runtime_factory,
                run_limits_factory=lambda _scenario: RunLimits(run_timeout_seconds=args.timeout_seconds),
            )
            report = await runner.evaluate(scenarios)
            p = build_experiment_provenance(
                project_root=PROJECT_ROOT,
                provider="deepseek",
                model=model,
                strategy_arm=arm,
                repetition=repetition,
                catalog_path=args.catalog,
                catalog_paths=(
                    PROJECT_ROOT / "data" / "eval" / "legacy_core_scenarios.json",
                    args.catalog,
                ),
                rubric_path=args.rubric,
                experiment_config=config,
            )
            provenance.append(p)
            for result in report.results:
                raw = _artifact(result)
                checks = dict(raw["checks"])
                checks.update(_rag_checks({**raw, "answer": result.answer}, arm, result.scenario_id))
                assessment = assess_scenario_quality(
                    specs[result.scenario_id],
                    raw,
                    engineering_checks=checks,
                )
                rows.append(
                    {
                        "scenario_id": result.scenario_id,
                        "repetition": repetition,
                        "strategy_arm": arm,
                        "quality": assessment.to_dict(),
                        "engineering_passed": result.passed,
                        "answer": result.answer,
                        "actual_tools": list(result.actual_tools),
                        "tool_results": list(result.tool_results),
                        "event_types": list(result.event_types),
                        "usage": dict(result.usage),
                        "latency_ms": result.latency_ms,
                        "error": result.error,
                        "rag_checks": checks,
                        "provenance": p,
                    }
                )

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row["strategy_arm"]].append(row)
    summaries = []
    for arm in ARMS:
        values = grouped[arm]
        scores = [float(item["quality"]["overall_score"]) for item in values if item["quality"].get("overall_score") is not None]
        summaries.append(
            {
                "arm": arm,
                "runs": len(values),
                "quality_passed": sum(bool(item["quality"]["quality_passed"]) for item in values),
                "quality_pass_rate": round(sum(bool(item["quality"]["quality_passed"]) for item in values) / len(values), 4) if values else 0.0,
                "average_quality_score": round(sum(scores) / len(scores), 4) if scores else None,
                # These are intentionally separate from the generic quality
                # dimensions: contract evidence can be valid even when the
                # RAG arm did not retrieve a citation.
                "rag_evidence_support_passed": sum(bool(item.get("rag_checks", {}).get("evidence_support", {}).get("passed")) for item in values),
                "rag_uncertainty_handling_passed": sum(bool(item.get("rag_checks", {}).get("uncertainty_handling", {}).get("passed")) for item in values),
                "model_calls": sum(int(item["usage"].get("model_calls") or 0) for item in values),
                "input_tokens": sum(int(item["usage"]["input_tokens"]) for item in values) if all(item["usage"].get("input_tokens") is not None for item in values) else None,
                "average_latency_ms": round(sum(float(item.get("latency_ms") or 0) for item in values) / len(values), 3) if values else None,
            }
        )
    payload = {
        "evaluation_kind": "strategy_quality_experiment",
        "experiment_id": "P4_rag",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider": "deepseek",
        "model": model,
        "experiment_config": config,
        "case_specs": {key: value.to_dict() for key, value in specs.items()},
        "provenance_records": provenance,
        "arms": summaries,
        "results": rows,
        "decision": "retain_current_rag_pending_holdout",
        "limitations": [
            "P4 uses three focused tuning queries; retrieval and final-answer quality are reported separately.",
            "RAG-off intentionally cannot claim evidence support; it is a baseline for unsupported-answer behavior.",
            "Cost status is not_configured.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_markdown(args.output, payload)
    print(json.dumps({"output": str(args.output), "arms": summaries}, ensure_ascii=False))
    return 1 if any(item.get("error") for item in rows) else 0


def _write_markdown(output: Path, payload: dict[str, Any]) -> None:
    lines = [
        "# P4 RAG Strategy Experiment",
        "",
        f"- provider: `{payload['provider']}`",
        f"- model: `{payload['model']}`",
        "- holdout: not used",
        "",
        "| arm | quality pass | avg quality | RAG evidence support | RAG uncertainty handling | model calls | input tokens | latency ms |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for item in payload["arms"]:
        lines.append(
            f"| {item['arm']} | {item['quality_passed']}/{item['runs']} ({item['quality_pass_rate']:.4f}) | {item['average_quality_score']} | "
            f"{item['rag_evidence_support_passed']}/{item['runs']} | {item['rag_uncertainty_handling_passed']}/{item['runs']} | "
            f"{item['model_calls']} | {item['input_tokens']} | {item['average_latency_ms']} |"
        )
    lines.extend(["", "## Interpretation", "", "RAG retrieval success and answer quality are separate dimensions. A RAG-off answer may be fluent but cannot be counted as evidence-supported without a source."])
    output.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json")
    parser.add_argument("--rubric", type=Path, default=RUBRIC_PATH)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--timeout-seconds", type=float, default=90.0)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data" / "eval" / "strategy" / "p4_rag_deepseek.json")
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
