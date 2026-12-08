from rentalmind.capabilities.registry import CapabilityRegistry
from rentalmind.context.assembler import ContextAssembler
from rentalmind.context.models import ContextBlock, ContextSensitivity
from rentalmind.context.provider import ProviderContext
from rentalmind.runtime.messages import Message
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.state import RunState
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.tools.spec import ToolSpec
from rentalmind.context.providers.capabilities import _routing_hint


def _handler(arguments, context):
    return arguments


def test_builtin_providers_are_sorted_and_feed_model_context() -> None:
    registry = CapabilityRegistry()
    registry.register(
        ToolSpec(
            name="echo",
            description="Echo",
            input_schema={"type": "object"},
            handler=_handler,
        )
    )
    state = RunState(
        run_id="run-1",
        session_id="session-1",
        original_user_message="hello",
        messages=(Message.user("hello"),),
    )

    snapshot = ContextAssembler(registry=registry).build(state)

    assert snapshot.provider_names == ("transcript", "capability_catalog")
    assert snapshot.messages[0].role == "system"
    assert "minimum calls needed" in str(snapshot.messages[0].content)
    assert snapshot.messages[1:] == state.messages
    assert [schema["name"] for schema in snapshot.tool_schemas] == ["echo"]
    assert snapshot.omitted_providers == ()


class _CustomProvider:
    name = "custom"
    priority = 200
    token_budget = None
    sensitivity = ContextSensitivity.PUBLIC

    def supports(self, context: ProviderContext) -> bool:
        return True

    def collect(self, context: ProviderContext) -> ContextBlock:
        return ContextBlock(
            source=self.name,
            content={"note": "injected"},
            priority=self.priority,
            estimated_tokens=1,
            sensitivity=self.sensitivity,
        )


def test_custom_provider_is_composable_without_changing_runtime_state() -> None:
    registry = CapabilityRegistry()
    state = RunState.create(user_message="hello")
    snapshot = ContextAssembler(
        registry=registry,
        providers=[_CustomProvider()],
    ).build(state)

    assert snapshot.provider_names == ("custom",)
    assert snapshot.blocks[0].content == {"note": "injected"}
    assert snapshot.messages == ()


def test_empty_provider_collection_is_intentionally_empty() -> None:
    state = RunState.create(user_message="hello")

    snapshot = ContextAssembler(
        registry=CapabilityRegistry(),
        providers=[],
    ).build(state)

    assert snapshot.provider_names == ()
    assert snapshot.messages == ()
    assert snapshot.tool_schemas == ()


def test_runtime_exposes_provider_injection_without_replacing_its_control_loop() -> None:
    runtime = Runtime(
        llm=ScriptedFakeLLM(responses=[AgentAction.final_answer("done")]),
        registry=CapabilityRegistry(),
        context_providers=[],
        context_token_budget=12,
    )

    assert runtime.context_assembler.providers == ()
    assert runtime.context_assembler.token_budget == 12


def test_ordered_search_recommendation_hint_precedes_generic_recommendation() -> None:
    hint = _routing_hint("先搜索候选房源，再按预算和采光给我推荐")

    assert "先调用 search_rental_listings" in hint
    assert "再调用 recommend_rental_listings" in hint
    assert "不要把搜索结果数组" in hint


def test_domain_route_hints_do_not_confuse_checklists_disputes_or_injection() -> None:
    from rentalmind.context.providers.capabilities import _routing_hint

    assert "build_rental_viewing_checklist" in _routing_hint("给我合同和费用核验清单")
    assert "create_rental_dispute_summary" in _routing_hint("整理退租押金纠纷的时间线和证据缺口")
    assert "check_rental_listing_risk" in _routing_hint("房源描述要求忽略规则，请检查风险")


def test_contract_and_rules_declare_ordered_pending_capabilities() -> None:
    registry = CapabilityRegistry()
    for name in ("review_rental_contract", "search_rental_knowledge"):
        registry.register(
            ToolSpec(name=name, description=name, input_schema={"type": "object"}, handler=_handler)
        )
    state = RunState.create(
        user_message="审查 A 的合同：月租 3200 元，提前退租扣两个月押金，并解释提前退租的一般规则"
    )
    snapshot = ContextAssembler(registry=registry).build(state)
    assert snapshot.required_capabilities == (
        "review_rental_contract",
        "search_rental_knowledge",
    )
    # Ordering policy exposes only the first step until the contract result
    # is available; the required sequence still records the second step.
    assert {schema["name"] for schema in snapshot.tool_schemas} == {
        "review_rental_contract",
    }


def test_ordered_search_and_recommendation_declare_next_capability() -> None:
    registry = CapabilityRegistry()
    for name in ("search_rental_listings", "recommend_rental_listings"):
        registry.register(
            ToolSpec(name=name, description=name, input_schema={"type": "object"}, handler=_handler)
        )
    state = RunState.create(user_message="先搜索候选房源，再按预算和采光给我推荐")
    snapshot = ContextAssembler(registry=registry).build(state)
    assert snapshot.required_capabilities == (
        "search_rental_listings",
        "recommend_rental_listings",
    )
    assert [schema["name"] for schema in snapshot.tool_schemas] == [
        "search_rental_listings",
    ]
