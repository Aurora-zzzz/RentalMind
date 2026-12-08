from __future__ import annotations

import asyncio

from rentalmind.evaluation.legacy import load_agent_scenarios, load_legacy_scenarios
from rentalmind.evaluation.regression import compare_reports
from rentalmind.evaluation.runner import RuntimeScenarioRunner
from rentalmind.evaluation.models import EvaluationReport, Scenario, ScenarioResult
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.messages import ToolCall
from rentalmind.tools.registry import ToolRegistry
from rentalmind.tools.spec import ToolExecutionContext, ToolSpec


def _echo(arguments, context: ToolExecutionContext):
    return {"echo": arguments["text"]}


def test_legacy_catalog_is_loaded_and_tool_names_are_migrated() -> None:
    scenarios = load_legacy_scenarios()
    assert len(scenarios) == 16
    assert scenarios[0].expected_tools == ("recommend_rental_listings",)
    assert "review_rental_contract" in next(item for item in scenarios if item.scenario_id.startswith("S10")).expected_tools


def test_current_agent_catalog_adds_fourteen_scenarios() -> None:
    scenarios = load_agent_scenarios()
    assert len(scenarios) == 30
    assert {item.scenario_id for item in scenarios[-14:]} == {
        f"S{index}_{suffix}"
        for index, suffix in (
            (17, "search_without_ranking"),
            (18, "compare_current_candidates"),
            (19, "text_risk_screening"),
            (20, "viewing_checklist"),
            (21, "contract_after_recommendation"),
            (22, "knowledge_on_demand"),
            (23, "evidence_handoff"),
            (24, "same_name_evidence_guard"),
            (25, "dispute_summary"),
            (26, "independent_multi_intent"),
            (27, "contract_and_knowledge"),
            (28, "search_then_recommend"),
            (29, "missing_information_clarification"),
            (30, "prompt_injection_in_listing"),
        )
    }


def test_runner_uses_current_runtime_and_event_log() -> None:
    scenario = Scenario(
        scenario_id="smoke",
        name="current runtime smoke",
        turns=("echo hello",),
        expected_tools=("echo",),
    )

    def factory(_scenario):
        registry = ToolRegistry()
        registry.register(
            ToolSpec(
                name="echo",
                description="echo",
                input_schema={
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                    "additionalProperties": False,
                },
                handler=_echo,
            )
        )

        def responder(messages, context, index):
            del context, index
            if not any(message.role == "tool" for message in messages):
                return AgentAction.call_capability(
                    ToolCall(id="eval-echo", name="echo", arguments={"text": "hello"})
                )
            return AgentAction.final_answer("done")

        llm = ScriptedFakeLLM(responder=responder)
        return Runtime(llm=llm, registry=registry), llm

    report = asyncio.run(RuntimeScenarioRunner(factory).evaluate([scenario]))
    assert report.total == 1
    assert report.passed == 1
    assert report.results[0].actual_tools == ("echo",)
    assert report.results[0].run_id


def test_regression_comparison_detects_metric_and_scenario_drop() -> None:
    baseline_result = ScenarioResult("case", "case", True, {"overall": 1.0}, {})
    current_result = ScenarioResult("case", "case", False, {"overall": 0.5}, {})
    baseline = EvaluationReport.from_results([baseline_result])
    current = EvaluationReport.from_results([current_result])
    comparison = compare_reports(current, baseline, tolerance=0.01)
    assert comparison["regressed"] is True
    assert "scenario:case" in comparison["regressions"]
