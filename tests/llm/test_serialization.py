import json

from rentalmind.context.models import ContextSnapshot
from rentalmind.llm.serialization import serialize_anthropic_request
from rentalmind.runtime.messages import Message, ToolCall


def test_canonical_messages_and_tools_map_to_anthropic_request() -> None:
    context = ContextSnapshot(
        messages=(),
        tool_schemas=(
            {
                "name": "echo",
                "description": "Echo input",
                "version": "1",
                "kind": "tool",
                "input_schema": {"type": "object"},
            },
        ),
        blocks=(),
        provider_names=(),
    )
    messages = (
        Message.system("Be concise"),
        Message.user("hello"),
        Message.assistant(
            tool_calls=(
                ToolCall(id="call-1", name="echo", arguments={"text": "hi"}),
            )
        ),
        Message.tool_result(
            tool_call_id="call-1",
            name="echo",
            content={"status": "success", "output": {"echo": "hi"}},
        ),
    )

    request = serialize_anthropic_request(
        messages=messages,
        context=context,
        model="deepseek-flash",
        max_tokens=256,
    )

    assert request["model"] == "deepseek-flash"
    assert request["system"] == "Be concise"
    assert request["tools"] == [
        {
            "name": "echo",
            "description": "Echo input",
            "input_schema": {"type": "object"},
        }
    ]
    assert request["messages"][0] == {"role": "user", "content": "hello"}
    assert request["messages"][1]["content"][0] == {
        "type": "tool_use",
        "id": "call-1",
        "name": "echo",
        "input": {"text": "hi"},
    }
    assert request["messages"][2]["role"] == "user"
    assert request["messages"][2]["content"][0]["tool_use_id"] == "call-1"
    assert json.loads(request["messages"][2]["content"][0]["content"])["status"] == (
        "success"
    )


def test_required_capability_becomes_named_tool_choice() -> None:
    context = ContextSnapshot(
        messages=(),
        tool_schemas=(
            {"name": "review_rental_contract", "description": "Review", "input_schema": {"type": "object"}},
            {"name": "search_rental_knowledge", "description": "Search", "input_schema": {"type": "object"}},
        ),
        blocks=(),
        provider_names=(),
        required_capabilities=("review_rental_contract", "search_rental_knowledge"),
    )
    request = serialize_anthropic_request(
        messages=(Message.user("审查合同并解释规则"),),
        context=context,
        model="deepseek-flash",
        max_tokens=256,
    )
    assert request["tool_choice"] == {"type": "tool", "name": "review_rental_contract"}
