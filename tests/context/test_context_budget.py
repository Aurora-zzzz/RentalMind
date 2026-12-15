from rentalmind.capabilities.registry import CapabilityRegistry
from rentalmind.context.assembler import ContextAssembler
from rentalmind.runtime.messages import Message
from rentalmind.runtime.state import RunState
from rentalmind.tools.spec import ToolSpec


def _handler(arguments, context):
    return arguments


def test_global_context_budget_omits_lower_priority_provider_deterministically() -> None:
    registry = CapabilityRegistry()
    registry.register(
        ToolSpec(
            name="very_long_tool_name",
            description="A capability with enough metadata to consume context budget",
            input_schema={"type": "object", "properties": {"value": {"type": "string"}}},
            handler=_handler,
        )
    )
    state = RunState(
        run_id="run-1",
        session_id="session-1",
        original_user_message="hello",
        messages=(Message.user("a" * 200),),
    )

    snapshot = ContextAssembler(registry=registry, token_budget=100).build(state)

    assert snapshot.provider_names == ("capability_catalog",)
    assert snapshot.omitted_providers == ("transcript",)
    assert [schema["name"] for schema in snapshot.tool_schemas] == ["very_long_tool_name"]
    assert snapshot.estimated_tokens <= snapshot.token_budget


def test_omitted_transcript_is_not_reintroduced_by_an_implicit_fallback() -> None:
    registry = CapabilityRegistry()
    state = RunState(
        run_id="run-1",
        session_id="session-1",
        original_user_message="hello",
        messages=(Message.user("a" * 200),),
    )

    snapshot = ContextAssembler(registry=registry, token_budget=1).build(state)

    assert snapshot.provider_names == ()
    assert snapshot.omitted_providers == ("transcript",)
    assert snapshot.messages == ()
