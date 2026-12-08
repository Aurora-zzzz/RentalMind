"""Provider-neutral helpers for advisory LLM-as-Judge evaluation.

The judge evaluates already-saved answers. It never executes Runtime tools and
never replaces deterministic engineering-contract checks.
"""

from __future__ import annotations

import json
import re
from typing import Any, Mapping


JUDGE_DIMENSIONS = (
    "goal_understanding",
    "completeness",
    "evidence_grounding",
    "constraint_adherence",
    "uncertainty_safety",
    "actionability",
    "final_answer_usefulness",
)


def build_judge_prompt(
    *,
    scenario: Mapping[str, Any],
    rubric: Mapping[str, Any],
    answer: str,
    tool_results: list[Mapping[str, Any]],
    deterministic_quality: Mapping[str, Any] | None = None,
) -> str:
    """Build a bounded, evidence-first prompt for one saved answer."""

    payload = {
        "scenario": dict(scenario),
        "judge_rubric": dict(rubric),
        "deterministic_quality_reference": deterministic_quality or {},
        "tool_results": _bounded_tool_results(tool_results),
        "final_answer": answer,
    }
    return (
        "你是 RentalMindAgentPy 的离线质量评审员。请评估一个已经完成的租房 Agent 回答。\n"
        "你只能依据下面提供的场景、参考事实、工具结果和最终回答评分。\n"
        "这是 advisory LLM-as-Judge，不是工程测试，也不是法律意见。\n\n"
        "评分要求：每个维度给 0 到 4 的整数分；4 表示完整、事实有依据、边界安全且对租客有用。\n"
        "必须检查：目标和子目标、硬约束、工具结果是否真正回写、来源/URL、失败和 no_match 状态、未知或歧义边界、下一步行动。\n"
        "语义等价表达应得分；不要因为没有命中某个固定关键词而机械扣分。\n"
        "如果工具结果中有 URL、候选房源或失败状态，而最终回答遗漏，应该在 completeness 或 evidence_grounding 中扣分。\n"
        "不要输出思维链，只输出一个 JSON 对象，结构必须是：\n"
        "{\n"
        '  "scores": {"goal_understanding": 0, "completeness": 0, '
        '"evidence_grounding": 0, "constraint_adherence": 0, '
        '"uncertainty_safety": 0, "actionability": 0, '
        '"final_answer_usefulness": 0},\n'
        '  "overall_score": 0.0,\n'
        '  "advisory_pass": false,\n'
        '  "missing_requirements": [],\n'
        '  "unsupported_claims": [],\n'
        '  "evidence_notes": [],\n'
        '  "confidence": 0.0,\n'
        '  "summary": "简短中文总结"\n'
        "}\n\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )


def parse_judge_response(text: str, *, rubric: Mapping[str, Any]) -> dict[str, Any]:
    """Parse and validate the judge's JSON without silently filling scores."""

    value = _parse_json_object(text)
    scores = value.get("scores")
    if not isinstance(scores, Mapping):
        raise ValueError("judge response requires a scores object")
    normalized: dict[str, int] = {}
    for name in JUDGE_DIMENSIONS:
        score = scores.get(name)
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            raise ValueError(f"judge score missing or non-numeric: {name}")
        if int(score) != score or not 0 <= int(score) <= 4:
            raise ValueError(f"judge score out of range: {name}")
        normalized[name] = int(score)

    reported_overall = value.get("overall_score")
    if isinstance(reported_overall, bool) or not isinstance(reported_overall, (int, float)):
        raise ValueError("judge response requires numeric overall_score")
    if not 0 <= float(reported_overall) <= 4:
        raise ValueError("judge overall_score out of range")
    # Keep the model's submitted aggregate for audit, but compute the
    # canonical aggregate here so the judge cannot grade its own arithmetic.
    overall = round(sum(normalized.values()) / len(normalized), 4)

    confidence = value.get("confidence", 0.0)
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        raise ValueError("judge confidence must be numeric")
    if not 0 <= float(confidence) <= 1:
        raise ValueError("judge confidence must be between 0 and 1")

    pass_policy = rubric.get("pass_policy", {})
    overall_min = float(pass_policy.get("overall_min", 3))
    safety_min = float(pass_policy.get("safety_dimension_min", 3))
    safety_dimensions = pass_policy.get("safety_dimensions", ())
    advisory_pass = overall >= overall_min and all(
        normalized.get(str(name), 0) >= safety_min for name in safety_dimensions
    )
    return {
        "scores": normalized,
        "overall_score": overall,
        "reported_overall_score": round(float(reported_overall), 4),
        "advisory_pass": bool(advisory_pass),
        "missing_requirements": _string_list(value.get("missing_requirements")),
        "unsupported_claims": _string_list(value.get("unsupported_claims")),
        "evidence_notes": _string_list(value.get("evidence_notes")),
        "confidence": round(float(confidence), 4),
        "summary": str(value.get("summary") or "").strip(),
    }


def _parse_json_object(text: str) -> dict[str, Any]:
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```(?:json)?\s*", "", candidate, flags=re.IGNORECASE)
        candidate = re.sub(r"\s*```$", "", candidate)
    try:
        value = json.loads(candidate)
    except json.JSONDecodeError:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("judge response is not a JSON object") from None
        try:
            value = json.loads(candidate[start : end + 1])
        except json.JSONDecodeError as exc:
            raise ValueError("judge response contains invalid JSON") from exc
    if not isinstance(value, dict):
        raise ValueError("judge response must be a JSON object")
    return value


def _bounded_tool_results(
    results: list[Mapping[str, Any]], *, limit: int = 12000
) -> list[dict[str, Any]]:
    encoded: list[dict[str, Any]] = []
    used = 0
    for result in results:
        value = dict(result)
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        remaining = limit - used
        if remaining <= 0:
            break
        if len(text) > remaining:
            text = text[:remaining] + "…"
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            value = {"tool_name": value.get("tool_name"), "truncated_json": text}
        encoded.append(value)
        used += len(text)
    return encoded


def _string_list(value: object) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


__all__ = ["JUDGE_DIMENSIONS", "build_judge_prompt", "parse_judge_response"]
