"""Provider-neutral messages used by the runtime transcript."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

MessageRole = Literal["system", "user", "assistant", "tool"]
MessageContent = str | dict[str, Any] | list[Any]


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A model request to invoke one registered capability."""

    id: str
    name: str
    arguments: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "arguments": self.arguments}

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "ToolCall":
        return cls(
            id=str(value["id"]),
            name=str(value["name"]),
            arguments=dict(value.get("arguments", {})),
        )


@dataclass(frozen=True, slots=True)
class Message:
    """Canonical transcript message.

    Provider-specific roles and content envelopes are created only by an LLM
    adapter. The runtime keeps tool-call/result identity explicit here.
    """

    role: MessageRole
    content: MessageContent = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None
    name: str | None = None

    @classmethod
    def system(cls, content: str) -> "Message":
        return cls(role="system", content=content)

    @classmethod
    def user(cls, content: str) -> "Message":
        return cls(role="user", content=content)

    @classmethod
    def assistant(
        cls,
        content: str = "",
        *,
        tool_calls: tuple[ToolCall, ...] = (),
    ) -> "Message":
        return cls(role="assistant", content=content, tool_calls=tool_calls)

    @classmethod
    def tool_result(
        cls,
        *,
        tool_call_id: str,
        name: str,
        content: MessageContent,
    ) -> "Message":
        return cls(
            role="tool",
            content=content,
            tool_call_id=tool_call_id,
            name=name,
        )

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "role": self.role,
            "content": self.content,
        }
        if self.tool_calls:
            result["tool_calls"] = [call.to_dict() for call in self.tool_calls]
        if self.tool_call_id is not None:
            result["tool_call_id"] = self.tool_call_id
        if self.name is not None:
            result["name"] = self.name
        return result

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Message":
        return cls(
            role=value["role"],
            content=value.get("content", ""),
            tool_calls=tuple(
                ToolCall.from_dict(item) for item in value.get("tool_calls", [])
            ),
            tool_call_id=value.get("tool_call_id"),
            name=value.get("name"),
        )

