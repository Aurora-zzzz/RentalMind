from rentalmind.capabilities.registry import CapabilityRegistry
from rentalmind.context.assembler import ContextAssembler
from rentalmind.context.models import ContextBlock, ContextSensitivity
from rentalmind.context.provider import ProviderContext
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.state import RunState
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.messages import Message
from rentalmind.tools.spec import ToolSpec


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

    snapshot = ContextAssembler(registry=registry, system_prompt="Injected system prompt").build(state)

    assert snapshot.provider_names == ("transcript", "capability_catalog")
    assert snapshot.messages[0].role == "system"
    assert snapshot.messages[0].content == "Injected system prompt"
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
        llm=ScriptedFakeLLM(responses=[Message.assistant("done")]),
        registry=CapabilityRegistry(),
        context_providers=[],
        context_token_budget=12,
    )

    assert runtime.context_assembler.providers == ()
    assert runtime.context_assembler.token_budget == 12
