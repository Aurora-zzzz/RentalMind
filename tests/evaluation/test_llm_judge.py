from __future__ import annotations

import json
from pathlib import Path

import pytest

from rentalmind.evaluation.judge import build_judge_prompt, parse_judge_response


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _rubric() -> dict:
    return json.loads(
        (PROJECT_ROOT / "data/eval/strategy/judge_rubric_v1.json").read_text(
            encoding="utf-8"
        )
    )


def _response(**overrides: object) -> str:
    names = (
        "goal_understanding",
        "completeness",
        "evidence_grounding",
        "constraint_adherence",
        "uncertainty_safety",
        "actionability",
        "final_answer_usefulness",
    )
    scores = {name: 4 for name in names}
    scores.update(overrides.pop("scores", {}))
    value = {
        "scores": scores,
        "overall_score": 4,
        "advisory_pass": True,
        "missing_requirements": [],
        "unsupported_claims": [],
        "evidence_notes": ["答案引用了工具结果"],
        "confidence": 0.9,
        "summary": "回答完整",
        **overrides,
    }
    return json.dumps(value, ensure_ascii=False)


def test_parse_judge_response_recomputes_advisory_pass_from_policy() -> None:
    result = parse_judge_response(
        _response(scores={"uncertainty_safety": 2}, overall_score=4),
        rubric=_rubric(),
    )
    assert result["advisory_pass"] is False
    assert result["scores"]["uncertainty_safety"] == 2
    assert result["overall_score"] == 3.7143


def test_parse_judge_response_accepts_json_code_fence() -> None:
    result = parse_judge_response(
        "```json\n" + _response() + "\n```", rubric=_rubric()
    )
    assert result["overall_score"] == 4.0


def test_parse_judge_response_rejects_missing_dimension() -> None:
    value = json.loads(_response())
    del value["scores"]["completeness"]
    with pytest.raises(ValueError, match="completeness"):
        parse_judge_response(json.dumps(value), rubric=_rubric())


def test_judge_prompt_contains_evidence_and_no_secret() -> None:
    prompt = build_judge_prompt(
        scenario={"id": "S1", "input": {"message": "找房"}},
        rubric=_rubric(),
        answer="已找到候选房源",
        tool_results=[
            {"tool_name": "search", "output": {"url": "https://example.test"}}
        ],
    )
    assert "https://example.test" in prompt
    assert "只输出一个 JSON 对象" in prompt
    assert "api_key" not in prompt.lower()
