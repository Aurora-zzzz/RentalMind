"""Provider-neutral LLM request and response contracts."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import asdict, dataclass
from time import perf_counter
from typing import Any, Protocol

from ..context.models import ContextSnapshot
from ..runtime.messages import Message


@dataclass(frozen=True, slots=True)
class ModelUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class ModelResponse:
    message: Message
    raw: object | None = None
    finish_reason: str | None = None
    usage: ModelUsage | None = None
    provider_metadata: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class ModelRequest:
    messages: tuple[Message, ...]
    context: ContextSnapshot
    options: dict[str, Any] | None = None
    purpose: str | None = None


class LLMClient(Protocol):
    async def respond(
        self,
        *,
        messages: tuple[Message, ...],
        context: ContextSnapshot,
        options: dict[str, Any] | None = None,
        purpose: str | None = None,
    ) -> ModelResponse:
        """Return a provider-neutral model response.

        Implementations own provider-specific serialization. Runtime owns
        message validation and execution after this method returns.
        """



model_activity: ContextVar[list[dict] | None] = ContextVar("model_activity", default=None)


async def respond_with_activity(llm, *, purpose, **kwargs):
    buffer = model_activity.get()
    started = perf_counter()
    response = None
    failed = False
    try:
        response = await llm.respond(purpose=purpose, **kwargs)
        return response
    except Exception as exc:
        response = exc
        failed = True
        raise
    finally:
        if buffer is not None:
            usage = getattr(response, "usage", None)
            buffer.append({
                "purpose": purpose, "duration_ms": round((perf_counter() - started) * 1000, 3),
                "status": "failed" if failed else "completed" if response else "interrupted",
                "usage": asdict(usage) if usage else None,
                "provider_metadata": getattr(response, "provider_metadata", None),
                "finish_reason": getattr(response, "finish_reason", None),
            })
