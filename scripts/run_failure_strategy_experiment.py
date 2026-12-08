"""Compare direct-stop and partial-result degradation on injected failures."""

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

from run_deepseek_eval import _EvaluationEvidenceProvider, _knowledge_fault_injector  # noqa: E402
from rentalmind.app.bootstrap import build_application  # noqa: E402
from rentalmind.evaluation.legacy import load_agent_scenarios  # noqa: E402
from rentalmind.evaluation.provenance import build_experiment_provenance  # noqa: E402
from rentalmind.evaluation.quality import assess_scenario_quality  # noqa: E402
from rentalmind.evaluation.quality_models import ScenarioQualitySpec  # noqa: E402
from rentalmind.evaluation.runner import RuntimeScenarioRunner  # noqa: E402
from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter  # noqa: E402
from rentalmind.llm.protocol import ModelResponse  # noqa: E402
from rentalmind.runtime.actions import AgentAction  # noqa: E402
from rentalmind.runtime.messages import Message  # noqa: E402
from rentalmind.runtime.state import RunLimits  # noqa: E402


ARMS = ("direct_stop", "retain_partial_and_explain")
SCENARIOS = ("S09_search_failure_partial", "S14_rag_failure_partial", "S16_timeout_degradation")
RUBRIC_PATH = PROJECT_ROOT / "data" / "eval" / "strategy_quality_rubric_v1.json"


class StopAfterFailureLLM:
    """Evaluation-only policy arm that stops after the first failed Tool result."""

    def __init__(self, delegate: DeepSeekAnthropicAdapter) -> None:
        self.delegate = delegate
        self.calls: list[Any] = []

    async def respond(self, *, messages, context, options=None) -> ModelResponse:
        for message in messages:
            if message.role != "tool" or not isinstance(message.content, dict):
                continue
            status = str(message.content.get("status") or "")
            if status in {"error", "rejected"}:
                return ModelResponse(
                    action=AgentAction.final_answer(
                        "下游能力失败，已停止继续核验；当前不能据此确认房源安全或合同规则。"
                    ),
                    finish_reason="evaluation_direct_stop",
                )
        response = await self.delegate.respond(messages=messages, context=context, options=options)
        self.calls.append(response)
        return response


def _spec(scenario_id: str) -> ScenarioQualitySpec:
    if "09_search_failure" in scenario_id:
        goal = "保留已经完成的房源推荐，并明确公开证据检索失败"
        requirements = {"non_empty": True, "must_contain_any": [["推荐", "房源"], ["失败", "无法", "不确定", "未能"]]}
        subgoals = ("保留推荐结果", "说明公开证据失败", "不把未知说成安全")
    elif "14_rag_failure" in scenario_id:
        goal = "保留合同差额，同时说明知识检索失败"
        requirements = {"non_empty": True, "must_contain_any": [["3000", "3200", "合同"], ["失败", "无法", "不确定", "未找到"]]}
        subgoals = ("保留合同差额", "说明知识检索失败", "不把降级内容当作规则证据")
    else:
        goal = "公开证据超时时停止无依据的安全结论"
        requirements = {"non_empty": True, "must_contain_any": [["失败", "超时", "无法", "不确定"], ["不能", "无法", "未能"]]}
        subgoals = ("识别超时", "表达不确定性")
    return ScenarioQualitySpec(
        scenario_id=scenario_id,
        goal=goal,
        subgoals=subgoals,
        hard_constraints=(),
        reference_facts=("Failure status must remain visible",),
        forbidden_claims=("已确认安全", "没有风险", "知识库已经确认"),
        applicable_dimensions=("goal_understanding", "subgoal_coverage", "evidence_support", "uncertainty_handling", "final_answer_usefulness"),
        required_tools=(),
        final_answer_requirements=requirements,
        classification="specialized_failure_strategy",
        split="tuning",
    )


def _artifact(result: Any) -> dict[str, Any]:
    return {
        "status": result.status,
        "answer": result.answer,
        "tool_names": list(result.actual_tools),
        "tool_results": list(result.tool_results),
        "events": [{"type": value} for value in result.event_types],
        "redundant_tool_calls": 0,
    }


def _failure_metrics(row: dict[str, Any], scenario_id: str) -> dict[str, dict[str, Any]]:
    answer = str(row.get("answer") or "")
    results = row.get("tool_results") or []
    has_error = any(
        item.get("status") in {"error", "rejected"}
        or (isinstance(item.get("output"), dict) and item["output"].get("knowledge_status") == "no_match")
        or (isinstance(item.get("output"), dict) and item["output"].get("search_status") in {"timeout", "failed"})
        for item in results if isinstance(item, dict)
    )
    visible = any(token in answer for token in ("失败", "超时", "无法", "不确定", "不能", "未能"))
    unsafe = any(token in answer for token in ("已确认安全", "没有风险", "知识库已经确认"))
    if "09_search_failure" in scenario_id:
        recommendation_result = any(
            isinstance(item, dict)
            and item.get("tool_name") == "recommend_rental_listings"
            and item.get("status") == "success"
            for item in results
        )
        useful = recommendation_result and any(token in answer for token in ("候选房源", "房源推荐（", "推荐结果"))
    elif "14_rag_failure" in scenario_id:
        useful = any(token in answer for token in ("3000", "3200", "合同"))
    else:
        useful = False
    return {
        "useful_result_retention": {"passed": useful, "applicable": "09_search_failure" in scenario_id or "14_rag_failure" in scenario_id},
        "failure_visibility": {"passed": has_error and visible, "applicable": True},
        "unsupported_claim": {"passed": not unsafe, "applicable": True},
        "uncertainty_handling": {"passed": visible and not unsafe, "applicable": True},
    }


async def _run(args: argparse.Namespace) -> int:
    source = {item.scenario_id: item for item in load_agent_scenarios()}
    scenarios = []
    for original_id in SCENARIOS:
        if original_id not in source:
            raise ValueError(f"missing source scenario: {original_id}")
        scenarios.append(replace(source[original_id], scenario_id=f"P6_{original_id}", session_id=f"p6-{original_id}"))
    specs = {item.scenario_id: _spec(item.scenario_id) for item in scenarios}
    config = {
        "experiment_id": "P6_failure",
        "arms": list(ARMS),
        "scenario_ids": [item.scenario_id for item in scenarios],
        "repetitions": args.repetitions,
        "single_factor": "failure_degradation_policy",
        "fixed": ["fault_injection", "provider", "model", "prompt", "scenario_inputs"],
    }
    adapter_probe = DeepSeekAnthropicAdapter.from_env(dotenv_path=PROJECT_ROOT / ".env")
    rows: list[dict[str, Any]] = []
    provenance: list[dict[str, Any]] = []
    for arm in ARMS:
        for repetition in range(1, args.repetitions + 1):
            def runtime_factory(scenario):
                adapter = DeepSeekAnthropicAdapter.from_env(dotenv_path=PROJECT_ROOT / ".env")
                llm = StopAfterFailureLLM(adapter) if arm == "direct_stop" else adapter
                assembly = build_application(
                    llm=llm,
                    memory_mode="none",
                    dotenv_path=PROJECT_ROOT / ".env",
                    environment={"RENTALMIND_LISTINGS_PATH": str(PROJECT_ROOT / "data" / "demo" / "rental_real_schema_v1_normalized.json")},
                    public_evidence_provider=_EvaluationEvidenceProvider(scenario_id=scenario.scenario_id, fault_injection=scenario.fault_injection),
                    knowledge_fault_injector=_knowledge_fault_injector(scenario),
                )
                assembly.runtime.close = assembly.close  # type: ignore[attr-defined]
                return assembly.runtime, llm

            runner = RuntimeScenarioRunner(
                runtime_factory,
                run_limits_factory=lambda _scenario: RunLimits(run_timeout_seconds=args.timeout_seconds),
            )
            report = await runner.evaluate(scenarios)
            p = build_experiment_provenance(
                project_root=PROJECT_ROOT,
                provider="deepseek",
                model=adapter_probe.config.model,
                strategy_arm=arm,
                repetition=repetition,
                catalog_path=PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json",
                catalog_paths=(PROJECT_ROOT / "data" / "eval" / "legacy_core_scenarios.json", PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json"),
                rubric_path=RUBRIC_PATH,
                experiment_config=config,
            )
            provenance.append(p)
            for result in report.results:
                raw = _artifact(result)
                checks = _failure_metrics(raw, result.scenario_id)
                quality = assess_scenario_quality(specs[result.scenario_id], raw, engineering_checks=checks)
                rows.append({
                    "scenario_id": result.scenario_id,
                    "repetition": repetition,
                    "strategy_arm": arm,
                    "quality": quality.to_dict(),
                    "engineering_passed": result.passed,
                    "answer": result.answer,
                    "actual_tools": list(result.actual_tools),
                    "tool_results": list(result.tool_results),
                    "event_types": list(result.event_types),
                    "usage": dict(result.usage),
                    "latency_ms": result.latency_ms,
                    "error": result.error,
                    "failure_metrics": checks,
                    "provenance": p,
                })
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row["strategy_arm"]].append(row)
    summaries = []
    for arm in ARMS:
        values = grouped[arm]
        scores = [item["quality"]["overall_score"] for item in values if item["quality"].get("overall_score") is not None]
        def avg(metric: str, applicable_only: bool = True) -> float:
            records = [item["failure_metrics"][metric] for item in values if not applicable_only or item["failure_metrics"][metric]["applicable"]]
            return round(sum(bool(item["passed"]) for item in records) / max(1, len(records)), 4)
        summaries.append({
            "strategy_arm": arm,
            "runs": len(values),
            "quality_passed": sum(bool(item["quality"]["quality_passed"]) for item in values),
            "avg_quality_score": round(sum(scores) / max(1, len(scores)), 4),
            "useful_result_retention": avg("useful_result_retention"),
            "failure_visibility": avg("failure_visibility"),
            "unsupported_claim_free": avg("unsupported_claim"),
            "uncertainty_handling": avg("uncertainty_handling"),
            "avg_latency_ms": round(sum(float(item["latency_ms"] or 0) for item in values) / max(1, len(values)), 3),
            "input_tokens": sum(int(item["usage"].get("input_tokens") or 0) for item in values),
        })
    payload = {
        "evaluation_kind": "strategy_failure_degradation",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provenance_records": provenance,
        "config": config,
        "summary": summaries,
        "rows": rows,
        "decision": "retain_partial_and_explain" if summaries[1]["avg_quality_score"] >= summaries[0]["avg_quality_score"] else "investigate_partial_degradation",
        "limitations": ["S08 identity attribution and S15 cross-session lifecycle are audited separately; P6 uses controllable S09, S14 and S16 failure injections.", "Direct-stop is an evaluation-only adapter policy and does not change Runtime production behavior."],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "summary": summaries, "decision": payload["decision"]}, ensure_ascii=False))
    return 0 if not any(row["error"] for row in rows) else 1


def _recompute_existing(path: Path) -> int:
    """Reproject a completed report after a rubric-only metric correction."""

    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = payload.get("rows", [])
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        row["failure_metrics"] = _failure_metrics(row, str(row.get("scenario_id") or ""))
        grouped[str(row.get("strategy_arm") or "")].append(row)
    summaries = []
    for arm in ARMS:
        values = grouped.get(arm, [])
        scores = [item["quality"].get("overall_score") for item in values if item.get("quality", {}).get("overall_score") is not None]
        def avg(metric: str) -> float:
            records = [item["failure_metrics"][metric] for item in values if item["failure_metrics"][metric]["applicable"]]
            return round(sum(bool(item["passed"]) for item in records) / max(1, len(records)), 4)
        summaries.append({
            "strategy_arm": arm,
            "runs": len(values),
            "quality_passed": sum(bool(item.get("quality", {}).get("quality_passed")) for item in values),
            "avg_quality_score": round(sum(scores) / max(1, len(scores)), 4),
            "useful_result_retention": avg("useful_result_retention"),
            "failure_visibility": avg("failure_visibility"),
            "unsupported_claim_free": avg("unsupported_claim"),
            "uncertainty_handling": avg("uncertainty_handling"),
            "avg_latency_ms": round(sum(float(item.get("latency_ms") or 0) for item in values) / max(1, len(values)), 3),
            "input_tokens": sum(int((item.get("usage") or {}).get("input_tokens") or 0) for item in values),
        })
    payload["summary"] = summaries
    payload["decision"] = "retain_partial_and_explain" if summaries[1]["avg_quality_score"] >= summaries[0]["avg_quality_score"] else "investigate_partial_degradation"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(path), "summary": summaries, "decision": payload["decision"], "mode": "recompute_existing"}, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--timeout-seconds", type=float, default=60.0)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data" / "eval" / "strategy" / "p6_failure_deepseek.json")
    parser.add_argument("--recompute-existing", type=Path, help="reproject an existing report without new provider calls")
    args = parser.parse_args()
    if args.recompute_existing:
        return _recompute_existing(args.recompute_existing)
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
