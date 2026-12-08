"""Small deterministic Plan Compiler for the rental domain.

The compiler turns accepted user goals into an advisory execution graph. It
does not call tools and it does not own a loop. Runtime remains the only
component allowed to execute a plan.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

from ..understanding.models import IntentSet
from .models import Plan, PlanStep, PlanStepStatus


class PlanCompiler(Protocol):
    def compile(
        self,
        *,
        user_message: str,
        intent_set: IntentSet,
    ) -> Plan | None:
        """Compile only when the intent set represents a multi-step task."""


@dataclass(frozen=True, slots=True)
class DeterministicPlanCompiler:
    """Domain-neutral compiler with a small rental capability vocabulary."""

    plan_id_prefix: str = "rental-plan"

    def compile(self, *, user_message: str, intent_set: IntentSet) -> Plan | None:
        if len(intent_set.intents) < 2 and not intent_set.relations:
            return None

        steps: list[PlanStep] = []
        previous_id: str | None = None
        step_ids = {
            intent.intent_id: f"step-{index}"
            for index, intent in enumerate(intent_set.intents, start=1)
        }
        for index, intent in enumerate(intent_set.intents, start=1):
            step_id = f"step-{index}"
            candidate_capabilities = _capabilities_for_intent(intent.type)
            dependencies = tuple(
                step_ids[item.from_intent_id]
                for item in intent_set.relations
                if item.to_intent_id == intent.intent_id
                and item.relation.value == "depends_on"
            )
            if not dependencies and previous_id and _is_ordered_request(user_message):
                dependencies = (previous_id,)
            status = PlanStepStatus.READY if not dependencies else PlanStepStatus.PENDING
            steps.append(
                PlanStep(
                    step_id=step_id,
                    objective=str(intent.entities.get("text", intent.type)),
                    input_requirements=intent.required_inputs,
                    candidate_capabilities=candidate_capabilities,
                    dependencies=dependencies,
                    completion_condition=(
                        "The user goal is answered with verified tool evidence."
                        if candidate_capabilities
                        else "The model has addressed this goal using the available evidence."
                    ),
                    status=status,
                )
            )
            previous_id = step_id

        return Plan(
            plan_id=f"{self.plan_id_prefix}-{uuid4().hex[:10]}",
            version=1,
            objective=user_message.strip() or "Complete the user's goals.",
            steps=tuple(steps),
            global_constraints=(
                "Use only capabilities exposed by the Runtime registry.",
                "Treat request understanding as advisory and verify it against the user message.",
            ),
            completion_condition="All required user goals are answered.",
        )


def _capabilities_for_intent(intent_type: str) -> tuple[str, ...]:
    normalized = intent_type.lower()
    if normalized in {"search_listings", "search", "find_rental"}:
        return ("search_rental_listings",)
    if normalized in {"recommend_listings", "recommend"}:
        return ("recommend_rental_listings",)
    if normalized in {"compare_listings", "compare"}:
        return ("compare_rental_listings",)
    if normalized in {"listing_risk", "risk"}:
        return ("check_rental_listing_risk",)
    if normalized in {"viewing_checklist", "viewing"}:
        return ("build_rental_viewing_checklist",)
    if normalized in {"contract_review", "review_contract"}:
        return ("review_rental_contract",)
    if normalized in {"knowledge_query", "rental_knowledge", "knowledge"}:
        return ("search_rental_knowledge",)
    if normalized in {"listing_verification", "verify_listing", "public_evidence"}:
        return ("search_public_evidence", "build_listing_verification_report")
    if normalized in {"dispute_summary", "rental_dispute", "human_handoff"}:
        return ("create_rental_dispute_summary",)
    return ()


def _is_ordered_request(user_message: str) -> bool:
    lowered = user_message.lower()
    return any(marker in lowered for marker in ("先", "然后", "之后", "再", "first", "then", "after"))
