from __future__ import annotations

import json
from pathlib import Path

from rentalmind.evaluation.quality import assess_scenario_quality
from rentalmind.evaluation.quality_models import QUALITY_DIMENSIONS, ScenarioQualitySpec


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_frozen_rubric_covers_all_current_scenarios() -> None:
    rubric = json.loads(
        (PROJECT_ROOT / "data" / "eval" / "strategy_quality_rubric_v1.json").read_text(
            encoding="utf-8"
        )
    )
    specs = [ScenarioQualitySpec.from_mapping(item) for item in rubric["scenarios"]]
    assert len(specs) == 30
    assert len({item.scenario_id for item in specs}) == 30
    assert all(item.goal and item.subgoals for item in specs)
    assert all(
        item.classification == "engineering_only" or item.final_answer_requirements
        for item in specs
    )
    assert specs[-1].forbidden_tools == () or isinstance(specs[-1].forbidden_tools, tuple)
    assert all(
        set(item.applicable_dimensions).issubset(set(QUALITY_DIMENSIONS))
        for item in specs
    )


def test_holdout_is_frozen_and_does_not_overwrite_catalog() -> None:
    holdout = json.loads(
        (PROJECT_ROOT / "data" / "eval" / "strategy_holdout_v1.json").read_text(
            encoding="utf-8"
        )
    )
    ids = [item["scenario_id"] for item in holdout["scenarios"]]
    assert len(ids) >= 10
    assert len(ids) == len(set(ids))
    assert not set(ids).intersection({
        "S01_recommend_budget_lighting",
        "S04_exclude_listing",
        "S06_text_risk_boundary",
        "S13_contract_rag_on_demand",
        "S21_contract_after_recommendation",
        "S24_same_name_evidence_guard",
        "S26_independent_multi_intent",
        "S28_search_then_recommend",
    })


def test_not_applicable_dimensions_do_not_contribute_to_quality_score() -> None:
    spec = ScenarioQualitySpec(
        scenario_id="TEST_na",
        goal="只验证最终回答",
        subgoals=("给出回答",),
        hard_constraints=(),
        reference_facts=(),
        forbidden_claims=(),
        applicable_dimensions=("final_answer_usefulness", "evidence_support"),
        final_answer_requirements={"non_empty": True},
    )
    result = assess_scenario_quality(spec, {"status": "completed", "answer": "已回答"})
    assert result.dimensions["evidence_support"].applicable is False
    assert result.dimensions["evidence_support"].score is None
    assert result.overall_score == 1.0


def test_correct_tool_trajectory_does_not_hide_missing_final_answer() -> None:
    spec = ScenarioQualitySpec(
        scenario_id="TEST_answer_gap",
        goal="调用核验工具并回答用户",
        subgoals=("执行核验", "说明结论"),
        hard_constraints=(),
        reference_facts=(),
        forbidden_claims=(),
        applicable_dimensions=("subgoal_coverage", "tool_selection_quality", "final_answer_usefulness"),
        required_tools=("check_rental_listing_risk",),
        final_answer_requirements={"non_empty": True, "must_contain_all": ["风险"]},
    )
    result = assess_scenario_quality(
        spec,
        {
            "status": "completed",
            "answer": "",
            "tool_names": ["check_rental_listing_risk"],
        },
    )
    assert result.dimensions["tool_selection_quality"].score == 1.0
    assert result.dimensions["final_answer_usefulness"].score == 0.0
    assert result.quality_passed is False
