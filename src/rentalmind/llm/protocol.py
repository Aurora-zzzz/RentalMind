"""Provider-neutral LLM request and response contracts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from ..context.models import ContextSnapshot
from ..runtime.actions import AgentAction
from ..runtime.messages import Message


@dataclass(frozen=True, slots=True)
class ModelUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class ModelResponse:
    action: AgentAction
    raw: object | None = None
    finish_reason: str | None = None
    usage: ModelUsage | None = None
    provider_metadata: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class ModelRequest:
    messages: tuple[Message, ...]
    context: ContextSnapshot
    options: dict[str, Any] | None = None


class LLMClient(Protocol):
    async def respond(
        self,
        *,
        messages: tuple[Message, ...],
        context: ContextSnapshot,
        options: dict[str, Any] | None = None,
    ) -> ModelResponse:
        """Return a provider-neutral model response.

        Implementations own provider-specific serialization. Runtime owns
        action validation and execution after this method returns.
        """

