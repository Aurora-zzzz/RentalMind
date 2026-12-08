"""Context blocks and immutable snapshots."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from ..runtime.messages import Message


class ContextSensitivity(StrEnum):
    PUBLIC = "public"
    PRIVATE = "private"
    RESTRICTED = "restricted"


@dataclass(frozen=True, slots=True)
class ContextBlock:
    source: str
    content: dict[str, Any]
    priority: int = 0
    estimated_tokens: int = 0
    sensitivity: ContextSensitivity = ContextSensitivity.PUBLIC


@dataclass(frozen=True, slots=True)
class ContextSnapshot:
    messages: tuple[Message, ...]
    tool_schemas: tuple[dict[str, Any], ...]
    blocks: tuple[ContextBlock, ...]
    provider_names: tuple[str, ...]
    omitted_providers: tuple[str, ...] = ()
    token_budget: int | None = None
    estimated_tokens: int = 0
    # A provider may declare a bounded, user-visible capability sequence for
    # an explicit multi-step request. Runtime/LLM adapters may use the first
    # pending capability as a tool-choice hint; the sequence is never a
    # second execution loop or a source of business facts.
    required_capabilities: tuple[str, ...] = ()

