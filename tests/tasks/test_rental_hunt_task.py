from __future__ import annotations

import pytest

from rentalmind.domain.rental.workflows.rental_search import RentalSearchWorkflow
from rentalmind.tasks.models import TaskState
from rentalmind.workflows.models import ConstraintPatch, TaskObservation


def test_rental_workflow_offers_bounded_area_adaptation_after_empty_search() -> None:
    workflow = RentalSearchWorkflow()
    task = TaskState.create(
        task_type="rental_hunt",
        user_id="u1",
        session_id="s1",
        goal="帮我找房",
        hard_constraints={"max_rent": 5_000},
        current_constraints={"district": "不存在区域", "max_rent": 5_000},
    )

    updated, evaluation = workflow.observe(
        task,
        TaskObservation(
            capability_name="search_rental_listings",
            status="success",
            output={"total_matches": 0, "listings": []},
        ),
    )

    assert updated.search_round == 1
    assert any(option.option_id == "expand_area" for option in evaluation.options)
    adapted = workflow.apply_patch(
        updated,
        ConstraintPatch(current_constraints={"district": None}),
        reason="没有结果，扩大区域",
    )
    assert adapted.current_constraints == {"max_rent": 5_000}
    assert adapted.adaptation_count == 1


def test_rental_workflow_rejects_hard_budget_change_and_unknown_patch() -> None:
    workflow = RentalSearchWorkflow()
    task = TaskState.create(
        task_type="rental_hunt",
        user_id="u1",
        session_id="s1",
        goal="帮我找房",
        hard_constraints={"max_rent": 5_000},
        current_constraints={"max_rent": 5_000},
    )
    with pytest.raises(ValueError, match="hard rental constraints"):
        workflow.apply_patch(
            task,
            ConstraintPatch(current_constraints={"max_rent": 5_500}),
            reason="预算不够",
        )
    with pytest.raises(ValueError, match="unsupported"):
        workflow.apply_patch(
            task,
            ConstraintPatch(current_constraints={"secret_field": True}),
            reason="非法字段",
        )
