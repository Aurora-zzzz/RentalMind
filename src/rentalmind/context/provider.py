"""Context Provider contract."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..capabilities.registry import CapabilityRegistry
from ..memory.models import MemoryReadResult
from ..runtime.messages import Message
from ..runtime.state import RunState
from ..tasks.models import TaskState
from .models import ContextBlock, ContextSensitivity


@dataclass(frozen=True, slots=True)
class ProviderContext:
    state: RunState
    registry: CapabilityRegistry
    # Runtime may preload one immutable MemoryReadResult for this Run.  The
    # Provider only formats it; it never performs storage I/O.
    memory_result: MemoryReadResult | None = None
    task_state: TaskState | None = None
    # A RunContextCompactor may provide a bounded transcript projection. It
    # never replaces the canonical messages in RunState.
    transcript_messages: tuple[Message, ...] | None = None


class ContextProvider(Protocol):
    name: str
    priority: int
    token_budget: int | None
    sensitivity: ContextSensitivity

    def supports(self, context: ProviderContext) -> bool:
        """Return whether this provider should contribute to this snapshot."""

    def collect(self, context: ProviderContext) -> ContextBlock:
        """Return one immutable context block."""

