"""Deterministic scripted Fake LLM for offline Runtime tests."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from ..context.models import ContextSnapshot
from ..runtime.messages import Message
from .protocol import ModelResponse


Responder = Callable[
    [tuple[Message, ...], ContextSnapshot, int],
    Message,
]


@dataclass(frozen=True, slots=True)
class FakeLLMCall:
    index: int
    messages: tuple[Message, ...]
    context: ContextSnapshot
    purpose: str | None = None


class ScriptedFakeLLM:
    """Return a sequence of messages or calculate one from the transcript."""

    def __init__(
        self,
        responses: Sequence[Message] | None = None,
        *,
        responder: Responder | None = None,
    ) -> None:
        if responses is not None and responder is not None:
            raise ValueError("responses and responder are mutually exclusive")
        self._responses = list(responses or [])
        self._responder = responder
        self.calls: list[FakeLLMCall] = []

    async def respond(
        self,
        *,
        messages: tuple[Message, ...],
        context: ContextSnapshot,
        options: dict[str, Any] | None = None,
        purpose: str | None = None,
    ) -> ModelResponse:
        index = len(self.calls)
        self.calls.append(FakeLLMCall(index=index, messages=messages, context=context, purpose=purpose))
        if self._responder is not None:
            message = self._responder(messages, context, index)
        else:
            if not self._responses:
                raise RuntimeError("Fake LLM script exhausted")
            message = self._responses.pop(0)
        if not isinstance(message, Message):
            raise TypeError("Fake LLM responder must return Message")
        return ModelResponse(message=message)

