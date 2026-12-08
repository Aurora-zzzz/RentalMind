"""Canonical Runtime message and tool-schema serialization."""

from __future__ import annotations

import json
from typing import Any

from ..context.models import ContextSnapshot
from ..runtime.messages import Message, ToolCall


def serialize_anthropic_request(
    *,
    messages: tuple[Message, ...],
    context: ContextSnapshot,
    model: str,
    max_tokens: int,
    system: str | None = None,
) -> dict[str, Any]:
    """Build an Anthropic-compatible request without provider SDK objects."""

    system_parts: list[str] = []
    provider_messages: list[dict[str, Any]] = []
    for message in messages:
        if message.role == "system":
            system_parts.append(_content_as_text(message.content))
            continue
        provider_messages.append(_serialize_message(message))

    if system:
        system_parts.insert(0, system)

    request: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": provider_messages,
    }
    if system_parts:
        request["system"] = "\n\n".join(part for part in system_parts if part)
    tools = serialize_anthropic_tools(context.tool_schemas)
    if tools:
        request["tools"] = tools
    if context.required_capabilities and tools:
        first = context.required_capabilities[0]
        if any(tool["name"] == first for tool in tools):
            # Anthropic-compatible providers support a named tool choice. It
            # is applied only to the first pending capability declared by the
            # deterministic Context policy; after success the next snapshot
            # selects the next one, so Runtime still owns all loop/budget
            # decisions.
            request["tool_choice"] = {"type": "tool", "name": first}
    return request


def serialize_anthropic_tools(
    schemas: tuple[dict[str, Any], ...],
) -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = []
    for schema in schemas:
        name = schema.get("name")
        description = schema.get("description", "")
        input_schema = schema.get("input_schema")
        if not isinstance(name, str) or not name:
            continue
        if not isinstance(input_schema, dict):
            input_schema = {"type": "object"}
        tools.append(
            {
                "name": name,
                "description": str(description),
                "input_schema": input_schema,
            }
        )
    return tools


def _serialize_message(message: Message) -> dict[str, Any]:
    if message.role == "user":
        return {"role": "user", "content": _content_for_provider(message.content)}
    if message.role == "assistant":
        content: list[dict[str, Any]] = []
        text = _content_as_text(message.content)
        if text:
            content.append({"type": "text", "text": text})
        content.extend(_serialize_tool_use(call) for call in message.tool_calls)
        return {"role": "assistant", "content": content or ""}
    if message.role == "tool":
        result_content = _content_as_text(message.content)
        return {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": message.tool_call_id or "",
                    "content": result_content,
                }
            ],
        }
    raise ValueError(f"unsupported canonical message role: {message.role}")


def _serialize_tool_use(call: ToolCall) -> dict[str, Any]:
    return {
        "type": "tool_use",
        "id": call.id,
        "name": call.name,
        "input": call.arguments,
    }


def _content_for_provider(content: object) -> str | list[Any]:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return content
    return _content_as_text(content)


def _content_as_text(content: object) -> str:
    if isinstance(content, str):
        return content
    return json.dumps(content, ensure_ascii=False, separators=(",", ":"))
