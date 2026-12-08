"""Fact-only rental dispute summary generation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence


@dataclass(frozen=True, slots=True)
class RentalDisputeSummary:
    reason: str
    timeline: tuple[str, ...]
    evidence: tuple[str, ...]
    evidence_gaps: tuple[str, ...]
    next_steps: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": True,
            "tool_name": "create_rental_dispute_summary",
            "reason": self.reason,
            "timeline": list(self.timeline),
            "evidence": list(self.evidence),
            "evidence_gaps": list(self.evidence_gaps),
            "next_steps": list(self.next_steps),
            "external_ticket_created": False,
            "legal_conclusion": False,
            "limitations": [
                "这是事实整理和证据准备，不是法律意见。",
                "系统没有创建工单、联系对方或核验外部事实。",
            ],
        }


class RentalDisputeSummaryService:
    def build(
        self,
        *,
        reason: str,
        timeline: Sequence[str] = (),
        evidence: Sequence[str] = (),
    ) -> RentalDisputeSummary:
        clean_reason = _required(reason, "reason")
        clean_timeline = _strings(timeline, "timeline")
        clean_evidence = _strings(evidence, "evidence")
        gaps: list[str] = []
        if not clean_timeline:
            gaps.append("事件时间线")
        if not clean_evidence:
            gaps.append("合同、付款或沟通证据摘要")
        return RentalDisputeSummary(
            reason=clean_reason,
            timeline=clean_timeline,
            evidence=clean_evidence,
            evidence_gaps=tuple(gaps),
            next_steps=(
                "按日期整理合同、付款、聊天和现场交接材料。",
                "标记仍需向对方或专业人士核实的事实，不把推测写成结论。",
                "金额较大或涉及人身安全时，向当地专业人士或主管部门咨询。",
            ),
        )


def _required(value: str, name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{name} must be a non-empty string")
    return text[:500]


def _strings(values: Sequence[str], name: str) -> tuple[str, ...]:
    if not isinstance(values, (list, tuple)):
        raise ValueError(f"{name} must be an array of strings")
    if not all(isinstance(value, str) for value in values):
        raise ValueError(f"{name} must be an array of strings")
    return tuple(value.strip()[:500] for value in values if value.strip())[:30]


__all__ = ["RentalDisputeSummary", "RentalDisputeSummaryService"]
