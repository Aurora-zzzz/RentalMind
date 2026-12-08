"""Deterministic scripted Fake LLM for offline Runtime tests."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from ..runtime.actions import AgentAction
from ..context.models import ContextSnapshot
from ..runtime.messages import Message
from .protocol import ModelResponse


Responder = Callable[
    [tuple[Message, ...], ContextSnapshot, int],
    AgentAction,
]


@dataclass(frozen=True, slots=True)
class FakeLLMCall:
    index: int
    messages: tuple[Message, ...]
    context: ContextSnapshot


class ScriptedFakeLLM:
    """Return a sequence of actions or calculate one from the transcript."""

    def __init__(
        self,
        responses: Sequence[AgentAction] | None = None,
        *,
        responder: Responder | None = None,
    ) -> None:
        if responses is None and responder is None:
            raise ValueError("provide responses or responder")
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
    ) -> ModelResponse:
        index = len(self.calls)
        self.calls.append(FakeLLMCall(index=index, messages=messages, context=context))
        if self._responder is not None:
            action = self._responder(messages, context, index)
        else:
            if not self._responses:
                raise RuntimeError("Fake LLM script exhausted")
            action = self._responses.pop(0)
        if not isinstance(action, AgentAction):
            raise TypeError("Fake LLM responder must return AgentAction")
        return ModelResponse(action=action)

