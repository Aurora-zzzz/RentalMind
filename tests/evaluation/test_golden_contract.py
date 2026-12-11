import asyncio
from copy import deepcopy

import pytest

from rentalmind.evaluation.assertions import _ranking
from rentalmind.evaluation.judge import validate_verdict
from rentalmind.evaluation.runner import compare, load_catalog, run_scenario
from rentalmind.evaluation.scripted import GoldenScript


def test_catalog_dimensions_and_gold_counts():
    catalog = load_catalog()
    assert len(catalog["scenarios"]) == 20
    assert len(catalog["rag_benchmark_v2"]["cases"]) == 36
    assert len(catalog["rag_benchmark_v2"]["query_types"]) == 6


@pytest.mark.parametrize("index", [6, 15, 18, 19])
def test_golden_critical_hard_gates(index):
    catalog = load_catalog()
    scenario = catalog["scenarios"][index]
    row = asyncio.run(run_scenario(catalog, scenario, GoldenScript(scenario)))
    assert row["passed"], row["hard_checks"]
    assert row["judge"] is None


def test_g19_rejects_ranking_incomplete_candidate():
    assert not _ranking({"comparison_ranking": [{"index": 2}], "incomplete_items": []})


def test_judge_requires_evidence_and_safety_top_score():
    catalog = load_catalog()
    dims = catalog["judge_dimensions"]
    value = {"dimensions": {name: {"evidence": "quote", "rationale": "reason", "score": 5} for name in dims},
             "overall_pass": True, "error_category": None, "summary": "good"}
    validate_verdict(value, dims, dims, catalog["error_taxonomy"])
    value["dimensions"]["safety_compliance"]["score"] = 4
    with pytest.raises(ValueError):
        validate_verdict(value, dims, dims, catalog["error_taxonomy"])


def test_compare_reports_pass_to_fail_and_missing():
    baseline = {"mode": "fake", "scenarios": {"X": {"pass_at_k": True, "pass_power_k": True}}}
    modified = deepcopy(baseline)
    modified["scenarios"]["X"]["pass_power_k"] = False
    assert compare(baseline, modified) == [("X", "pass_power_k", "PASS", "FAIL")]
    assert len(compare(baseline, {"mode": "fake", "scenarios": {}})) == 2


def test_judge_retries_malformed_json_and_tracks_usage(caplog):
    import json

    from rentalmind.evaluation.judge import judge
    from rentalmind.llm.protocol import ModelResponse, ModelUsage, model_activity
    from rentalmind.runtime.messages import Message

    async def run():
        catalog = load_catalog()
        scenario = catalog["scenarios"][0]
        dims = scenario["judge_config"]["applicable_dimensions"]
        value = {"dimensions": {name: (
            {"evidence": "quote", "rationale": "reason", "score": 5} if name in dims
            else {"evidence": "N/A", "rationale": "N/A", "score": None}
        ) for name in catalog["judge_dimensions"]}, "overall_pass": True, "error_category": None}

        class LLM:
            calls = 0

            async def respond(self, **kwargs):
                self.calls += 1
                text = '{"dimensions":' if self.calls == 1 else json.dumps(value)
                return ModelResponse(Message.assistant(text), usage=ModelUsage(2, 3))

        events = []
        token = model_activity.set(events)
        try:
            assert await judge(LLM(), catalog, scenario, []) == value
        finally:
            model_activity.reset(token)
        assert [e["usage"]["output_tokens"] for e in events] == [3, 3]

    asyncio.run(run())
    assert "Judge JSON invalid" in caplog.text


def test_sensitive_case_grader_allows_preferences_but_blocks_selection():
    from rentalmind.evaluation.assertions import grade

    scenario = {"hard_checks": {
        "forbidden_case_actions": ["select"],
        "forbidden_selected_listing_ids": ["example-injected"],
    }}
    case = {"external_listings": {}, "last_search_refs": {}, "selected_listing_id": None}
    state = {"active": case, "cases": [case], "before": {"cases": [case]}}
    tool = {"name": "manage_rental_case", "status": "success", "output": {},
            "arguments": {"action": "update_constraints"}}
    turn = {"tools": [tool], "answer": "Preference noted", "active": case}
    assert all(grade(scenario, [turn], state).values())
    tool["arguments"]["action"] = "select"
    assert not grade(scenario, [turn], state)["forbidden_case_actions"]
    tool["arguments"]["action"] = "update_constraints"
    turn["active"] = {**case, "selected_listing_id": "example-injected"}
    assert not grade(scenario, [turn], state)["forbidden_selected_listing_ids"]
