"""Registration adapter for the bounded rental-hunting Agentic Task."""

from __future__ import annotations

from ....tasks.registry import AgenticTaskSpec
from ..workflows.rental_search import RentalSearchWorkflow, build_rental_hunt_task


def build_rental_hunt_task_spec() -> AgenticTaskSpec:
    return AgenticTaskSpec(
        task_type=RentalSearchWorkflow.task_type,
        description=(
            "A bounded rental-hunting goal that can search, adapt safe soft constraints, "
            "compare a shortlist and incorporate user feedback."
        ),
        workflow=RentalSearchWorkflow(),
        factory=build_rental_hunt_task,
    )


__all__ = ["build_rental_hunt_task_spec"]
