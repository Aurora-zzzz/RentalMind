import asyncio

from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.actions import AgentAction
from rentalmind.runtime.events import EventType
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.messages import ToolCall
from rentalmind.runtime.state import RunStatus
from rentalmind.tools.registry import ToolRegistry
from rentalmind.tools.spec import ToolSpec


def _upper(arguments, context):
    return {"value": arguments["value"].upper()}


def _lower(arguments, context):
    return {"value": arguments["value"].lower()}


def test_model_selects_from_dynamic_capability_catalog_and_runtime_records_it() -> None:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="upper",
            description="Uppercase text",
            input_schema={
                "type": "object",
                "properties": {"value": {"type": "string"}},
                "required": ["value"],
            },
            handler=_upper,
        )
    )
    registry.register(
        ToolSpec(
            name="lower",
            description="Lowercase text",
            input_schema={
                "type": "object",
                "properties": {"value": {"type": "string"}},
                "required": ["value"],
            },
            handler=_lower,
        )
    )

    def responder(messages, context, index):
        names = [schema["name"] for schema in context.tool_schemas]
        if index == 0:
            assert names == ["lower", "upper"]
            return AgentAction.call_capability(
                ToolCall(id="call-upper", name="upper", arguments={"value": "MiXeD"})
            )
        assert any(message.role == "tool" for message in messages)
        return AgentAction.final_answer("Uppercase result received")

    runtime = Runtime(llm=ScriptedFakeLLM(responder=responder), registry=registry)
    result = asyncio.run(runtime.run(user_message="uppercase this"))

    assert result.status == RunStatus.COMPLETED
    events = runtime.event_log.for_run(result.run_id)
    selections = [
        event for event in events if event.type == EventType.CAPABILITY_SELECTION_RECORDED
    ]
    assert selections[0].payload == {
        "name": "upper",
        "version": "1",
        "resolved": True,
    }
