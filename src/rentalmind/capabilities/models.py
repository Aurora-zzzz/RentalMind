"""Provider-neutral capability metadata and query models."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class CapabilityKind(StrEnum):
    TOOL = "tool"
    WORKFLOW = "workflow"
    AGENTIC_TASK = "agentic_task"


class CapabilitySource(StrEnum):
    """Implementation source; MCP is a transport, not a business kind."""

    LOCAL = "local"
    MCP = "mcp"


class CapabilityAvailability(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    DENIED = "denied"


@dataclass(frozen=True, slots=True)
class CapabilitySpec:
    name: str
    description: str
    kind: CapabilityKind = CapabilityKind.TOOL
    version: str = "1"
    input_schema: dict[str, Any] = field(default_factory=dict)
    output_schema: dict[str, Any] | None = None
    tags: tuple[str, ...] = ()
    required_scopes: tuple[str, ...] = ()
    side_effect: str = "none"
    timeout_seconds: float = 2.0
    priority: int = 0
    enabled: bool = True
    source: CapabilitySource = CapabilitySource.LOCAL
    provider: str | None = None
    remote_name: str | None = None

    def to_model_schema(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "kind": self.kind.value,
            "version": self.version,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
            "tags": list(self.tags),
            "required_scopes": list(self.required_scopes),
            "side_effect": self.side_effect,
            "source": self.source.value,
            "provider": self.provider,
            "remote_name": self.remote_name,
        }


@dataclass(frozen=True, slots=True)
class CapabilityQuery:
    kind: CapabilityKind | None = None
    tags: tuple[str, ...] = ()
    required_scopes: tuple[str, ...] = ()
    allow_side_effects: tuple[str, ...] = (
        "none",
        "read",
        "write",
        "external",
    )
    include_unavailable: bool = False


@dataclass(frozen=True, slots=True)
class CapabilityCandidate:
    name: str
    version: str
    kind: CapabilityKind
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None
    tags: tuple[str, ...]
    required_scopes: tuple[str, ...]
    side_effect: str
    availability: CapabilityAvailability
    priority: int = 0
    denial_reason: str | None = None
    source: CapabilitySource = CapabilitySource.LOCAL
    provider: str | None = None
    remote_name: str | None = None

    @classmethod
    def from_spec(
        cls,
        spec: CapabilitySpec,
        *,
        availability: CapabilityAvailability = CapabilityAvailability.AVAILABLE,
        denial_reason: str | None = None,
    ) -> "CapabilityCandidate":
        return cls(
            name=spec.name,
            version=spec.version,
            kind=spec.kind,
            description=spec.description,
            input_schema=spec.input_schema,
            output_schema=spec.output_schema,
            tags=spec.tags,
            required_scopes=spec.required_scopes,
            side_effect=spec.side_effect,
            availability=availability,
            priority=spec.priority,
            denial_reason=denial_reason,
            source=spec.source,
            provider=spec.provider,
            remote_name=spec.remote_name,
        )

    def to_model_schema(self) -> dict[str, Any]:
        value = {
            "name": self.name,
            "description": self.description,
            "kind": self.kind.value,
            "version": self.version,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
            "tags": list(self.tags),
            "required_scopes": list(self.required_scopes),
            "side_effect": self.side_effect,
            "source": self.source.value,
            "provider": self.provider,
            "remote_name": self.remote_name,
        }
        if self.availability != CapabilityAvailability.AVAILABLE:
            value["availability"] = self.availability.value
            value["denial_reason"] = self.denial_reason
        return value

