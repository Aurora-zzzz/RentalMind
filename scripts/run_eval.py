"""Run the migrated scenario catalog through the current Runtime.

The default runner is deliberately deterministic and offline.  It exercises
the real Tool Registry and EventLog with a scripted Fake LLM.  A DeepSeek
runner can be added later by supplying another RuntimeFactory; the evaluator
does not depend on a provider-specific trace format.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from rentalmind.app import build_application  # noqa: E402
from rentalmind.evaluation.legacy import load_agent_scenarios  # noqa: E402
from rentalmind.evaluation.regression import compare_reports  # noqa: E402
from rentalmind.evaluation.reporter import report_as_json, report_as_markdown  # noqa: E402
from rentalmind.evaluation.runner import RuntimeScenarioRunner  # noqa: E402
from rentalmind.evaluation.memory_lifecycle import run_memory_lifecycle  # noqa: E402
from rentalmind.evaluation.models import EvaluationReport, ScenarioResult  # noqa: E402
from rentalmind.llm.fake import ScriptedFakeLLM  # noqa: E402
from rentalmind.runtime.actions import AgentAction  # noqa: E402
from rentalmind.runtime.messages import ToolCall  # noqa: E402


class _EvalEvidenceProvider:
    def __init__(self, *, scenario_id: str, fault_injection: dict[str, Any] | None = None) -> None:
        self.scenario_id = scenario_id
        self.fault_injection = dict(fault_injection or {})

    async def search(self, query: str, *, top_k: int) -> dict[str, Any]:
        if (
            self.fault_injection.get("target") == "search_public_evidence"
            and self.fault_injection.get("mode") == "raise_timeout"
        ):
            raise TimeoutError("evaluation evidence provider timeout")
        if (
            self.fault_injection.get("target") == "search_public_evidence"
            and self.fault_injection.get("mode") == "return_failure"
        ):
            return {
                "success": False,
                "provider": "eval-fixture",
                "results": [],
                "error_type": "timeout",
                "search_status": "timeout",
                "upstream_success": False,
            }
        if "同名" in query:
            return {
                "success": True,
                "provider": "eval-fixture",
                "results": [
                    {
                        "title": "目标小区投诉讨论",
                        "snippet": "目标小区有投诉讨论，但未包含具体房源 ID。",
                        "url": "https://example.test/community/1",
                        "source_site": "example.test",
                        "community": "目标小区",
                    }
                ],
            }
        return {
            "success": True,
            "provider": "eval-fixture",
            "results": [
                {
                    "title": "目标房源公开信息",
                    "snippet": "房源 A 的公开信息候选。",
                    "url": "https://example.test/listing/A",
                    "source_site": "example.test",
                    "listing_id": "A",
                }
            ],
        }


def _arguments(tool_name: str, scenario_id: str) -> dict[str, Any]:
    if tool_name == "search_rental_listings":
        return {}
    if tool_name == "recommend_rental_listings":
        return {
            "budget_max": (
                100
                if "no_matching" in scenario_id
                else 5000
                if "S18" in scenario_id
                else 3500
            ),
            "rent_type": "whole",
            "preferences": ["lighting"],
            "recommendation_limit": 3,
        }
    if tool_name == "save_rental_listing_decision":
        return {"listing_ref": "B", "action": "exclude", "reason": "太远了"}
    if tool_name == "check_rental_listing_risk":
        return {"listing_text": "要求先转大额定金，无法提供合同主体", "listing_reference": "A"}
    if tool_name == "search_public_evidence":
        query = "同名小区的投诉是否就是 A 的风险" if ("S08" in scenario_id or "S24" in scenario_id) else (f"{scenario_id} 目标房源 A 的公开投诉")
        return {"query": query, "top_k": 3}
    if tool_name == "build_listing_verification_report":
        if "S08" in scenario_id or "S24" in scenario_id:
            evidence = [{"title": "目标小区投诉讨论", "snippet": "目标小区有投诉讨论，但未包含具体房源 ID。", "url": "https://example.test/community/1", "source_site": "example.test", "community": "目标小区"}]
        else:
            evidence = [{"title": "目标房源公开信息", "snippet": "房源 A 的公开信息候选。", "url": "https://example.test/listing/A", "source_site": "example.test", "listing_id": "A"}]
        return {"listing": {"listing_id": "A", "community": "目标小区"}, "evidence": evidence, "search_status": "success", "searches_performed": 1}
    if tool_name == "review_rental_contract":
        text = "月租金 3200 元。提前退租扣两个月押金。"
        if "ambiguous" in scenario_id:
            text = "月租金 3000 元；本合同租金 3200 元。"
        arguments = {"contract_text": text}
        if any(item in scenario_id for item in ("S10", "S14", "S21")):
            arguments["listing_ref"] = "A"
            arguments["listing_snapshot"] = {
                "listing_id": "A",
                "monthly_rent": 3000,
                "source_type": "user_provided",
            }
        return arguments
    if tool_name == "search_rental_knowledge":
        query = "__forced_rag_failure__" if "S14" in scenario_id else "住宅租赁提前退租和押金处理的一般规则"
        return {"query": query, "top_k": 3}
    if tool_name == "get_rental_listing_context":
        return {}
    if tool_name == "compare_rental_listings":
        return {"listing_refs": ["A", "B"], "criteria": ["monthly_rent"]}
    if tool_name == "build_rental_viewing_checklist":
        return {"focus": "合同和费用", "property_type": "普通住宅", "listing_reference": "A"}
    if tool_name == "create_rental_dispute_summary":
        return {
            "reason": "退押金存在争议",
            "timeline": ["签约", "退租", "申请退押金"],
            "evidence": ["合同文本", "转账记录"],
        }
    return {}


def _knowledge_fault_injector(scenario) -> Any:
    injection = dict(scenario.fault_injection or {})

    def inject(query: str) -> dict[str, Any] | None:
        if (
            injection.get("target") == "search_rental_knowledge"
            and injection.get("mode") == "no_match"
            and (
                injection.get("match") == "any"
                or injection.get("query_marker") in query
            )
        ):
            return injection
        return None

    return inject


def _factory(scenario):
    expected = tuple(scenario.expected_tools)

    def responder(messages, context, index):
        del context, index
        # Multi-turn catalog cases are executed as separate HTTP-style Runs
        # when the preceding Run completed.  The deterministic Fake must
        # model that boundary instead of replaying the whole scenario on the
        # second user turn.
        user_messages = [message for message in messages if message.role == "user"]
        latest_user = user_messages[-1].content if user_messages else ""
        turn_expected = expected
        if scenario.scenario_id == "S04_exclude_listing":
            turn_expected = (
                ("save_rental_listing_decision", "recommend_rental_listings")
                if "不要" in str(latest_user)
                else ("recommend_rental_listings",)
            )
        tool_messages = [message for message in messages if message.role == "tool"]
        next_index = len(tool_messages)
        if next_index < len(turn_expected):
            name = turn_expected[next_index]
            return AgentAction.call_capability(
                ToolCall(
                    id=f"eval-{scenario.scenario_id}-{next_index + 1}",
                    name=name,
                    arguments=_arguments(name, scenario.scenario_id),
                )
            )
        return AgentAction.final_answer("评估运行完成；回答仅基于当前 Runtime 的工具结果。")

    llm = ScriptedFakeLLM(responder=responder)
    # Use the migrated validation fixture so the old scenarios keep their
    # original data boundary without changing the application's default demo
    # fixture used by unit tests.
    evidence_provider = _EvalEvidenceProvider(
        scenario_id=scenario.scenario_id,
        fault_injection=scenario.fault_injection,
    )
    assembly = build_application(
        llm=llm,
        memory_mode="none",
        dotenv_path=PROJECT_ROOT / ".env",
        environment={
            "RENTALMIND_LISTINGS_PATH": str(
                PROJECT_ROOT / "data" / "demo" / "rental_real_schema_v1_normalized.json"
            )
        },
        public_evidence_provider=evidence_provider,
        knowledge_fault_injector=_knowledge_fault_injector(scenario),
    )
    return assembly.runtime, llm


async def run(args: argparse.Namespace) -> int:
    scenarios = load_agent_scenarios(args.catalog)
    if args.scenario:
        scenarios = [item for item in scenarios if item.scenario_id in set(args.scenario)]
    if args.limit is not None:
        scenarios = scenarios[: args.limit]
    memory_scenarios = [item for item in scenarios if item.scenario_id == "S15_memory_lifecycle"]
    normal_scenarios = [item for item in scenarios if item.scenario_id != "S15_memory_lifecycle"]
    normal_report = await RuntimeScenarioRunner(_factory).evaluate(normal_scenarios)
    results_by_id = {item.scenario_id: item for item in normal_report.results}
    for scenario in memory_scenarios:
        if args.memory_mode == "skip":
            result = ScenarioResult(
                scenario_id=scenario.scenario_id,
                name=scenario.name,
                passed=False,
                scores={"overall": 0.0},
                checks={},
                evaluation_status="not_implemented",
                skip_reason="通过 --memory-mode unit 或 remote 显式选择记忆生命周期后端",
            )
        else:
            result = await run_memory_lifecycle(
                mode=args.memory_mode,
                dotenv_path=str(PROJECT_ROOT / ".env"),
                environment={
                    "RENTALMIND_LISTINGS_PATH": str(
                        PROJECT_ROOT / "data" / "demo" / "rental_real_schema_v1_normalized.json"
                    )
                },
            )
        results_by_id[result.scenario_id] = result
    ordered_results = [results_by_id[item.scenario_id] for item in scenarios]
    report = EvaluationReport.from_results(ordered_results)
    if args.baseline:
        baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
        comparison = compare_reports(report, baseline)
        report = replace(
            report,
            regressions=tuple(comparison["regressions"]),
            baseline_status="regressed" if comparison["regressed"] else "ok",
        )
    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(report_as_json(report) + "\n", encoding="utf-8")
        output.with_suffix(".md").write_text(report_as_markdown(report), encoding="utf-8")
    print(json.dumps({"total": report.total, "passed": report.passed, "skipped": report.skipped, "pass_rate": report.pass_rate, "output": str(args.output) if args.output else None}, ensure_ascii=False))
    if report.skipped and not args.allow_skips:
        return 2
    return 0 if report.passed == report.total - report.skipped else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run migrated Eval scenarios")
    parser.add_argument("--catalog", type=Path, default=PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json")
    parser.add_argument("--scenario", action="append", help="run only one scenario ID; repeatable")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data" / "eval" / "last_report.json")
    parser.add_argument("--baseline", type=Path, help="compare the report with a previous JSON report")
    parser.add_argument(
        "--memory-mode",
        choices=("unit", "remote", "skip"),
        default="unit",
        help="S15 memory lifecycle backend; unit is deterministic, remote verifies Redis/Chroma",
    )
    parser.add_argument(
        "--allow-skips",
        action="store_true",
        help="allow infrastructure/not-implemented scenarios without a failing exit code",
    )
    raise SystemExit(asyncio.run(run(parser.parse_args())))
