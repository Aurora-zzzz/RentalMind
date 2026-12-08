"""Adaptive policy for a bounded rental-hunting task.

This workflow does not search, call an LLM, or run a loop.  It observes one
structured Tool result and exposes a small set of legal adaptations for the
main Runtime/model loop to choose from.
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from ....tasks.models import TaskLimits, TaskState
from ....workflows.contracts import AdaptiveWorkflow
from ....workflows.models import (
    AdaptationOption,
    ConstraintPatch,
    TaskObservation,
    WorkflowContext,
    WorkflowEvaluation,
)


_ALLOWED_CONSTRAINTS = {
    "city",
    "district",
    "max_rent",
    "bedrooms",
    "near_metro",
    "tags",
    "rent_type",
    "area_min",
    "area_max",
}


class RentalSearchWorkflow(AdaptiveWorkflow):
    task_type = "rental_hunt"
    allowed_capabilities = (
        "search_rental_listings",
        "recommend_rental_listings",
        "compare_rental_listings",
        "check_rental_listing_risk",
        "build_rental_viewing_checklist",
        "review_rental_contract",
    )

    def observe(
        self,
        task: TaskState,
        observation: TaskObservation,
    ) -> tuple[TaskState, WorkflowEvaluation]:
        output = observation.output
        candidate_refs = _candidate_refs(output)
        search_increment = int(
            observation.capability_name
            in {"search_rental_listings", "recommend_rental_listings"}
        )
        updated = task.with_observation(
            observation.to_dict(),
            candidate_refs=candidate_refs or None,
            search_round_increment=search_increment,
        )
        evaluation = self.evaluate(WorkflowContext(task=updated, observation=observation))
        # Keep the options in the persisted task projection so the next model
        # turn can see the same bounded choice set after a restart.
        updated = updated.with_workflow_options(
            tuple(item.to_dict() for item in evaluation.options)
        )
        return updated, evaluation

    def evaluate(self, context: WorkflowContext) -> WorkflowEvaluation:
        task = context.task
        observation = context.observation
        if observation is None:
            return WorkflowEvaluation(
                notes=(
                    "Start with a registered rental search or recommendation capability using current_constraints.",
                )
            )

        if observation.status != "success":
            return WorkflowEvaluation(
                ask_user=(
                    "租房能力调用失败。请确认是否重试，或补充/调整筛选条件。"
                ),
                notes=("The latest rental capability did not produce a usable observation.",),
            )

        total_matches = _match_count(observation.output)
        if total_matches > 0:
            if observation.capability_name == "recommend_rental_listings":
                return WorkflowEvaluation(
                    completion_ready=True,
                    notes=(
                        "A deterministic shortlist is available; the model may compare, risk-check, ask for feedback, or finish with trade-offs.",
                    ),
                )
            return WorkflowEvaluation(
                notes=(
                    "Candidates exist; the model may recommend, compare, verify risk, or finish without forcing every step.",
                )
            )

        if task.search_round >= task.limits.max_search_rounds:
            return WorkflowEvaluation(
                ask_user="已经达到自动调整和搜索轮次上限。请确认是否接受当前无匹配结果，或重新提出租房条件。",
                notes=("Search-round budget exhausted.",),
            )

        options: list[AdaptationOption] = []
        district = task.current_constraints.get("district")
        if district:
            options.append(
                AdaptationOption(
                    option_id="expand_area",
                    description=f"在保留其他条件的情况下扩大区域，不再只限制在{district}。",
                    patch=ConstraintPatch(current_constraints={"district": None}),
                )
            )
        if task.current_constraints.get("near_metro"):
            options.append(
                AdaptationOption(
                    option_id="relax_metro",
                    description="保留预算和户型，暂时放宽附近地铁偏好。",
                    patch=ConstraintPatch(current_constraints={"near_metro": None}),
                )
            )
        if task.current_constraints.get("area_min"):
            area_min = float(task.current_constraints["area_min"])
            options.append(
                AdaptationOption(
                    option_id="relax_area",
                    description="保留预算和区域，适度降低最低面积要求。",
                    patch=ConstraintPatch(
                        current_constraints={"area_min": max(1.0, round(area_min * 0.9, 1))}
                    ),
                )
            )
        # Increasing an explicit maximum budget or changing an explicit
        # bedroom requirement is always a user decision, not silent autonomy.
        if task.current_constraints.get("max_rent"):
            max_rent = float(task.current_constraints["max_rent"])
            options.append(
                AdaptationOption(
                    option_id="ask_budget",
                    description=f"询问用户是否把预算从{int(max_rent)}元上调。",
                    patch=ConstraintPatch(),
                    requires_user_confirmation=True,
                )
            )
        if not options:
            return WorkflowEvaluation(
                ask_user="当前条件没有找到房源，请补充区域、预算或户型条件。",
                notes=("No safe automatic adaptation is available.",),
            )
        return WorkflowEvaluation(
            options=tuple(options),
            notes=(
                "No candidates matched. The model must choose one bounded adaptation, ask the user, or stop with an explicit trade-off.",
            ),
        )

    def apply_patch(
        self,
        task: TaskState,
        patch: ConstraintPatch,
        *,
        reason: str,
    ) -> TaskState:
        del reason
        if task.adaptation_count >= task.limits.max_adaptations:
            raise ValueError("maximum task adaptations exceeded")
        if task.workflow_options:
            requested = {
                "current_constraints": dict(patch.current_constraints),
                "soft_preferences": dict(patch.soft_preferences),
            }
            if not any(
                requested == {
                    "current_constraints": dict(
                        (option.get("patch") or {}).get("current_constraints", {})
                    ),
                    "soft_preferences": dict(
                        (option.get("patch") or {}).get("soft_preferences", {})
                    ),
                }
                for option in task.workflow_options
            ):
                raise ValueError("task patch is not one of the current workflow options")
        unknown = set(patch.current_constraints) - _ALLOWED_CONSTRAINTS
        if unknown:
            raise ValueError(f"unsupported rental task constraints: {sorted(unknown)}")
        hard_changes = set(patch.current_constraints).intersection(task.hard_constraints)
        if hard_changes:
            raise ValueError(
                "hard rental constraints cannot be changed automatically: "
                + ", ".join(sorted(hard_changes))
            )
        current = dict(task.current_constraints)
        current.update(patch.current_constraints)
        current = {key: value for key, value in current.items() if value not in (None, "", [])}
        soft = dict(task.soft_preferences)
        soft.update(patch.soft_preferences)
        return task.with_adaptation(
            current_constraints=current,
            soft_preferences=soft,
        )


def build_rental_hunt_task(
    *,
    task_id: str | None,
    user_id: str,
    session_id: str,
    goal: str,
    entities: Mapping[str, Any] | None,
    limits: TaskLimits | None,
) -> TaskState:
    entities = dict(entities or {})
    if not entities:
        entities = _infer_entities(goal)
    allowed = {
        key: value
        for key, value in entities.items()
        if key in _ALLOWED_CONSTRAINTS and value not in (None, "", [])
    }
    # District is treated as a soft locality preference in the demo task so
    # the Agent may propose an adjacent-area search.  A future understanding
    # provider can mark explicit words such as “必须/只在” as hard metadata.
    hard_keys = {"city", "max_rent", "bedrooms", "rent_type"}
    hard = {key: value for key, value in allowed.items() if key in hard_keys}
    soft = {key: value for key, value in allowed.items() if key not in hard_keys}
    return TaskState.create(
        task_id=task_id,
        task_type=RentalSearchWorkflow.task_type,
        user_id=user_id,
        session_id=session_id,
        goal=goal,
        hard_constraints=hard,
        soft_preferences=soft,
        current_constraints=allowed,
        limits=limits,
    )


def _infer_entities(text: str) -> dict[str, Any]:
    """Small task-local fallback when the complexity gate skipped understanding."""

    entities: dict[str, Any] = {}
    city = re.search(r"(北京|上海|广州|深圳|杭州|成都|南京|苏州|武汉|西安|重庆|天津)", text)
    if city:
        entities["city"] = city.group(1)
    district = re.search(r"(浦东|浦西|闵行|静安|徐汇|黄浦|朝阳|海淀)(?:区)?", text)
    if district:
        entities["district"] = district.group(1)
    rent = re.search(r"(?:预算|不超过|最多|低于|以内)\s*(\d{3,6})", text)
    if rent:
        entities["max_rent"] = int(rent.group(1))
    bedrooms = re.search(r"([0-9一二两三四五六七八九十]+)\s*(?:室|居)", text)
    if bedrooms:
        value = bedrooms.group(1)
        entities["bedrooms"] = {
            "一": 1,
            "二": 2,
            "两": 2,
            "三": 3,
            "四": 4,
        }.get(value, int(value) if value.isdigit() else None)
    if "近地铁" in text or "地铁" in text:
        entities["near_metro"] = True
    return {key: value for key, value in entities.items() if value is not None}


def _match_count(output: Mapping[str, Any]) -> int:
    for key in ("total_matches", "candidate_count", "recommendation_count"):
        value = output.get(key)
        if isinstance(value, (int, float)):
            return int(value)
    for key in ("listings", "recommendations"):
        value = output.get(key)
        if isinstance(value, list):
            return len(value)
    return 0


def _candidate_refs(output: Mapping[str, Any]) -> tuple[str, ...]:
    refs: list[str] = []
    for key in ("listings", "recommendations"):
        value = output.get(key)
        if not isinstance(value, list):
            continue
        for item in value:
            if not isinstance(item, Mapping):
                continue
            listing = item.get("listing") if isinstance(item.get("listing"), Mapping) else item
            listing_id = listing.get("listing_id") if isinstance(listing, Mapping) else None
            if listing_id:
                refs.append(str(listing_id))
    return tuple(dict.fromkeys(refs))


__all__ = ["RentalSearchWorkflow", "build_rental_hunt_task"]
