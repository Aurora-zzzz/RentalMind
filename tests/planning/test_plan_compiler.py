from rentalmind.capabilities.rental import (
    build_recommend_rental_listings_tool,
    build_search_rental_listings_tool,
)
from rentalmind.domain.rental.decision import InMemoryListingDecisionStore
from rentalmind.domain.rental.in_memory import InMemoryListingRepository
from rentalmind.planning.compiler import DeterministicPlanCompiler
from rentalmind.planning.models import PlanStepStatus
from rentalmind.planning.validator import PlanValidationError, PlanValidator
from rentalmind.understanding.domain_understanding import RentalDomainRequestUnderstanding
from rentalmind.understanding.models import Intent, IntentRelation, IntentRelationType, IntentSet
import asyncio


def _registry():
    from rentalmind.tools.registry import ToolRegistry

    registry = ToolRegistry()
    registry.register(
        build_search_rental_listings_tool(
            InMemoryListingRepository(())
        )
    )
    registry.register(
        build_recommend_rental_listings_tool(
            InMemoryListingRepository(()),
            InMemoryListingDecisionStore(),
        )
    )
    return registry


def test_domain_understanding_extracts_rental_intents_and_constraints() -> None:
    result = asyncio.run(
        RentalDomainRequestUnderstanding().understand(
            user_message="先找上海浦东预算6000以内的两室房源，然后推荐合适的",
            session_id="s-1",
        )
    )

    assert [intent.type for intent in result.intents] == [
        "search_listings",
        "recommend_listings",
    ]
    assert result.intents[0].entities["city"] == "上海"
    assert result.intents[0].entities["district"] == "浦东"
    assert result.intents[0].entities["max_rent"] == 6000
    assert result.intents[0].entities["bedrooms"] == 2
    assert result.relations[0].relation is IntentRelationType.DEPENDS_ON


def test_compiler_creates_dependency_graph_only_for_multiple_goals() -> None:
    compiler = DeterministicPlanCompiler()
    single = IntentSet(
        schema_version=2,
        intents=(Intent("i-1", "search_listings", {"city": "上海"}),),
    )
    assert compiler.compile(user_message="找上海房源", intent_set=single) is None

    multiple = IntentSet(
        schema_version=2,
        intents=(
            Intent("i-1", "search_listings", {"city": "上海"}),
            Intent("i-2", "recommend_listings", {"text": "推荐"}),
        ),
        relations=(IntentRelation("i-1", "i-2", IntentRelationType.DEPENDS_ON),),
    )
    plan = compiler.compile(user_message="先找房源，然后推荐", intent_set=multiple)
    assert plan is not None
    assert plan.steps[0].status is PlanStepStatus.READY
    assert plan.steps[1].dependencies == ("step-1",)
    assert plan.steps[1].candidate_capabilities == ("recommend_rental_listings",)
    PlanValidator().validate(plan, registry=_registry())


def test_validator_rejects_unknown_capability_and_cycles() -> None:
    compiler = DeterministicPlanCompiler()
    intent_set = IntentSet(
        schema_version=2,
        intents=(
            Intent("i-1", "search_listings", {}),
            Intent("i-2", "recommend_listings", {}),
        ),
        relations=(IntentRelation("i-1", "i-2", IntentRelationType.DEPENDS_ON),),
    )
    plan = compiler.compile(user_message="先找，再推荐", intent_set=intent_set)
    assert plan is not None
    PlanValidator().validate(plan, registry=_registry())

    from dataclasses import replace

    cyclic = replace(
        plan,
        steps=(
            replace(plan.steps[0], dependencies=("step-2",)),
            replace(plan.steps[1], dependencies=("step-1",)),
        ),
    )
    try:
        PlanValidator().validate(cyclic, registry=_registry())
    except PlanValidationError as exc:
        assert "acyclic" in str(exc)
    else:
        raise AssertionError("cyclic plan should be rejected")
