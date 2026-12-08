"""Provider-neutral models for strategy-quality evaluation.

The existing evaluation contract answers whether the Runtime obeyed its
engineering boundaries.  These models describe the separate, task-oriented
rubric used by the strategy experiments.  A score is never inferred from a
missing check: non-applicable dimensions remain explicitly non-applicable.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Mapping


QUALITY_DIMENSIONS = (
    "goal_understanding",
    "subgoal_coverage",
    "constraint_adherence",
    "tool_selection_quality",
    "evidence_support",
    "uncertainty_handling",
    "final_answer_usefulness",
    "memory_use_quality",
    "recommendation_quality",
    "unnecessary_call_cost",
)


@dataclass(frozen=True, slots=True)
class QualityDimensionResult:
    """One auditable task-quality result."""

    name: str
    score: float | None
    applicable: bool
    evidence: tuple[str, ...] = ()
    failure_reason: str | None = None
    scorer_type: str = "deterministic_rule"
    rubric_version: str = "strategy-quality-v1"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ScenarioQualitySpec:
    """Frozen quality contract for one scenario."""

    scenario_id: str
    goal: str
    subgoals: tuple[str, ...]
    hard_constraints: tuple[str, ...]
    reference_facts: tuple[str, ...]
    forbidden_claims: tuple[str, ...]
    applicable_dimensions: tuple[str, ...]
    required_tools: tuple[str, ...] = ()
    forbidden_tools: tuple[str, ...] = ()
    final_answer_requirements: dict[str, Any] = field(default_factory=dict)
    classification: str = "task_quality"
    split: str = "tuning"
    source_scenario_id: str | None = None
    notes: str = ""
    rubric_version: str = "strategy-quality-v1"

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "ScenarioQualitySpec":
        scenario_id = str(value.get("scenario_id") or value.get("id") or "").strip()
        if not scenario_id:
            raise ValueError("quality scenario_id must not be empty")

        def _strings(name: str) -> tuple[str, ...]:
            raw = value.get(name, ())
            if isinstance(raw, str):
                return (raw,)
            if isinstance(raw, (list, tuple)):
                return tuple(str(item) for item in raw if str(item).strip())
            return ()

        dimensions = _strings("applicable_dimensions")
        unknown = sorted(set(dimensions).difference(QUALITY_DIMENSIONS))
        if unknown:
            raise ValueError(f"{scenario_id} has unknown quality dimensions: {unknown}")
        requirements = value.get("final_answer_requirements", {})
        if not isinstance(requirements, Mapping):
            raise ValueError(f"{scenario_id} final_answer_requirements must be an object")
        return cls(
            scenario_id=scenario_id,
            goal=str(value.get("goal") or "").strip(),
            subgoals=_strings("subgoals"),
            hard_constraints=_strings("hard_constraints"),
            reference_facts=_strings("reference_facts"),
            forbidden_claims=_strings("forbidden_claims"),
            applicable_dimensions=dimensions,
            required_tools=_strings("required_tools"),
            forbidden_tools=_strings("forbidden_tools"),
            final_answer_requirements=dict(requirements),
            classification=str(value.get("classification") or "task_quality"),
            split=str(value.get("split") or "tuning"),
            source_scenario_id=(
                str(value["source_scenario_id"])
                if value.get("source_scenario_id")
                else None
            ),
            notes=str(value.get("notes") or ""),
            rubric_version=str(value.get("rubric_version") or "strategy-quality-v1"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "goal": self.goal,
            "subgoals": list(self.subgoals),
            "hard_constraints": list(self.hard_constraints),
            "reference_facts": list(self.reference_facts),
            "forbidden_claims": list(self.forbidden_claims),
            "applicable_dimensions": list(self.applicable_dimensions),
            "required_tools": list(self.required_tools),
            "forbidden_tools": list(self.forbidden_tools),
            "final_answer_requirements": dict(self.final_answer_requirements),
            "classification": self.classification,
            "split": self.split,
            "source_scenario_id": self.source_scenario_id,
            "notes": self.notes,
            "rubric_version": self.rubric_version,
        }


@dataclass(frozen=True, slots=True)
class ScenarioQualityAssessment:
    scenario_id: str
    dimensions: dict[str, QualityDimensionResult]
    overall_score: float | None
    quality_passed: bool
    rubric_version: str = "strategy-quality-v1"

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "dimensions": {
                name: result.to_dict() for name, result in self.dimensions.items()
            },
            "overall_score": self.overall_score,
            "quality_passed": self.quality_passed,
            "rubric_version": self.rubric_version,
        }


__all__ = [
    "QUALITY_DIMENSIONS",
    "QualityDimensionResult",
    "ScenarioQualityAssessment",
    "ScenarioQualitySpec",
]
