"""Provider-neutral models for the four memory layers.

The models in this module are intentionally independent of Redis, Chroma and
any LLM provider.  They describe facts crossing the memory boundary; storage
adapters, policies and bounded write services consume these models without
owning Runtime state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Mapping

from ..runtime.messages import MessageContent


class MemoryLayer(StrEnum):
    """The four logical memory layers exposed to the rest of the system."""

    WORKING = "working"
    SUMMARY = "summary"
    PROFILE = "profile"
    EPISODIC = "episodic"


class EpisodicScope(StrEnum):
    """How far a query is allowed to search historical events."""

    NONE = "none"
    SESSION = "session"
    USER = "user"


class MemoryStatus(StrEnum):
    """A layer or operation status that can be reported without raising."""

    OK = "ok"
    SKIPPED = "skipped"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"
    INVALID = "invalid"


class MemoryCandidateKind(StrEnum):
    """Kinds of durable memory that may be extracted after a run."""

    PROFILE = "profile"
    EPISODIC = "episodic"


class MemoryRecordStatus(StrEnum):
    """Lifecycle for durable profile or episodic records."""

    ACTIVE = "active"
    SUPERSEDED = "superseded"
    ARCHIVED = "archived"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _freeze_mapping(value: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(value or {}))


def _string_tuple(value: Any, field_name: str) -> tuple[str, ...]:
    if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
        raise ValueError(f"{field_name} must be an array")
    return tuple(str(item) for item in value)


def _parse_datetime(value: Any, field_name: str) -> datetime:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be an ISO datetime") from exc


@dataclass(frozen=True, slots=True)
class WorkingTurn:
    """One short-lived conversational turn stored in Working Memory."""

    role: str
    content: MessageContent
    timestamp: datetime = field(default_factory=_utc_now)
    source_event_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.role.strip():
            raise ValueError("working turn role must not be empty")
        if self.source_event_id is not None and not self.source_event_id.strip():
            raise ValueError("source_event_id must not be blank when provided")
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata))

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "content": self.content,
            "timestamp": self.timestamp.isoformat(),
            "source_event_id": self.source_event_id,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "WorkingTurn":
        return cls(
            role=str(value.get("role", "")),
            content=value.get("content", ""),
            timestamp=_parse_datetime(value.get("timestamp"), "timestamp"),
            source_event_id=(
                str(value["source_event_id"])
                if value.get("source_event_id") is not None
                else None
            ),
            metadata=value.get("metadata", {}),
        )


@dataclass(frozen=True, slots=True)
class SessionSummary:
    """A versioned summary derived from one session's transcript."""

    session_id: str
    summary: str
    version: int = 1
    covered_event_seq: int = 0
    updated_at: datetime = field(default_factory=_utc_now)
    source_event_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.session_id.strip():
            raise ValueError("session_id must not be empty")
        if self.version <= 0:
            raise ValueError("summary version must be positive")
        if self.covered_event_seq < 0:
            raise ValueError("covered_event_seq must not be negative")
        object.__setattr__(
            self,
            "source_event_ids",
            tuple(str(item) for item in self.source_event_ids),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "summary": self.summary,
            "version": self.version,
            "covered_event_seq": self.covered_event_seq,
            "updated_at": self.updated_at.isoformat(),
            "source_event_ids": list(self.source_event_ids),
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "SessionSummary":
        return cls(
            session_id=str(value.get("session_id", "")),
            summary=str(value.get("summary", "")),
            version=int(value.get("version", 0)),
            covered_event_seq=int(value.get("covered_event_seq", 0)),
            updated_at=_parse_datetime(value.get("updated_at"), "updated_at"),
            source_event_ids=_string_tuple(value.get("source_event_ids", ()), "source_event_ids"),
        )


@dataclass(frozen=True, slots=True)
class ProfileDocument:
    """Structured, user-scoped durable preferences and entities."""

    user_id: str
    preferences: tuple[str, ...] = ()
    entities: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    version: int = 1
    updated_at: datetime = field(default_factory=_utc_now)
    source_event_ids: tuple[str, ...] = ()
    status: MemoryRecordStatus = MemoryRecordStatus.ACTIVE

    def __post_init__(self) -> None:
        if not self.user_id.strip():
            raise ValueError("user_id must not be empty")
        if self.version <= 0:
            raise ValueError("profile version must be positive")
        object.__setattr__(self, "preferences", tuple(str(item) for item in self.preferences))
        normalized_entities: dict[str, tuple[str, ...]] = {}
        for key, values in self.entities.items():
            if isinstance(values, (str, bytes)):
                normalized_entities[str(key)] = (str(values),)
            else:
                normalized_entities[str(key)] = tuple(str(item) for item in values)
        object.__setattr__(self, "entities", MappingProxyType(normalized_entities))
        object.__setattr__(self, "source_event_ids", tuple(str(item) for item in self.source_event_ids))

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "preferences": list(self.preferences),
            "entities": {key: list(values) for key, values in self.entities.items()},
            "version": self.version,
            "updated_at": self.updated_at.isoformat(),
            "source_event_ids": list(self.source_event_ids),
            "status": self.status.value,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "ProfileDocument":
        status = MemoryRecordStatus(str(value.get("status", MemoryRecordStatus.ACTIVE.value)))
        entities = value.get("entities", {})
        if not isinstance(entities, Mapping):
            raise ValueError("profile entities must be an object")
        return cls(
            user_id=str(value.get("user_id", "")),
            preferences=_string_tuple(value.get("preferences", ()), "preferences"),
            entities=entities,
            version=int(value.get("version", 0)),
            updated_at=_parse_datetime(value.get("updated_at"), "updated_at"),
            source_event_ids=_string_tuple(value.get("source_event_ids", ()), "source_event_ids"),
            status=status,
        )


@dataclass(frozen=True, slots=True)
class EpisodicEvent:
    """A durable historical event, not a copy of the raw conversation."""

    event_id: str
    user_id: str
    session_id: str
    event_type: str
    payload: Mapping[str, Any]
    listing_id: str | None = None
    action: str | None = None
    reason: str | None = None
    created_at: datetime = field(default_factory=_utc_now)
    source_event_id: str | None = None
    status: MemoryRecordStatus = MemoryRecordStatus.ACTIVE

    def __post_init__(self) -> None:
        for name, value in (
            ("event_id", self.event_id),
            ("user_id", self.user_id),
            ("session_id", self.session_id),
            ("event_type", self.event_type),
        ):
            if not value.strip():
                raise ValueError(f"{name} must not be empty")
        object.__setattr__(self, "payload", _freeze_mapping(self.payload))

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "event_type": self.event_type,
            "payload": dict(self.payload),
            "listing_id": self.listing_id,
            "action": self.action,
            "reason": self.reason,
            "created_at": self.created_at.isoformat(),
            "source_event_id": self.source_event_id,
            "status": self.status.value,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "EpisodicEvent":
        payload = value.get("payload", {})
        if not isinstance(payload, Mapping):
            raise ValueError("episodic payload must be an object")
        return cls(
            event_id=str(value.get("event_id", "")),
            user_id=str(value.get("user_id", "")),
            session_id=str(value.get("session_id", "")),
            event_type=str(value.get("event_type", "")),
            payload=payload,
            listing_id=(str(value["listing_id"]) if value.get("listing_id") is not None else None),
            action=(str(value["action"]) if value.get("action") is not None else None),
            reason=(str(value["reason"]) if value.get("reason") is not None else None),
            created_at=_parse_datetime(value.get("created_at"), "created_at"),
            source_event_id=(
                str(value["source_event_id"])
                if value.get("source_event_id") is not None
                else None
            ),
            status=MemoryRecordStatus(str(value.get("status", MemoryRecordStatus.ACTIVE.value))),
        )


@dataclass(frozen=True, slots=True)
class MemoryQuery:
    """Input to the deterministic query policy."""

    user_id: str
    session_id: str
    query_text: str = ""
    requested_scope: EpisodicScope | None = None
    filters: Mapping[str, str] = field(default_factory=dict)
    decision_question: bool = False
    intent_types: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.user_id.strip():
            raise ValueError("user_id must not be empty")
        if not self.session_id.strip():
            raise ValueError("session_id must not be empty")
        if self.requested_scope is not None:
            object.__setattr__(self, "requested_scope", EpisodicScope(self.requested_scope))
        object.__setattr__(self, "filters", _freeze_mapping(self.filters))
        object.__setattr__(self, "intent_types", tuple(str(item) for item in self.intent_types))


@dataclass(frozen=True, slots=True)
class MemoryQueryPlan:
    """The policy's explicit decision about what may be read."""

    user_id: str
    session_id: str
    include_working: bool = True
    include_summary: bool = True
    include_profile: bool = True
    episodic_scope: EpisodicScope = EpisodicScope.NONE
    filters: Mapping[str, str] = field(default_factory=dict)
    max_working_items: int = 20
    max_episodic_items: int = 5
    reason: str = "default"

    def __post_init__(self) -> None:
        if not self.user_id.strip():
            raise ValueError("user_id must not be empty")
        if not self.session_id.strip():
            raise ValueError("session_id must not be empty")
        object.__setattr__(self, "episodic_scope", EpisodicScope(self.episodic_scope))
        if self.max_working_items < 0 or self.max_episodic_items < 0:
            raise ValueError("memory limits must not be negative")
        object.__setattr__(self, "filters", _freeze_mapping(self.filters))

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "session_id": self.session_id,
            "include_working": self.include_working,
            "include_summary": self.include_summary,
            "include_profile": self.include_profile,
            "episodic_scope": self.episodic_scope.value,
            "filters": dict(self.filters),
            "max_working_items": self.max_working_items,
            "max_episodic_items": self.max_episodic_items,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class MemoryReadResult:
    """One immutable read result handed to Context assembly."""

    plan: MemoryQueryPlan
    working: tuple[WorkingTurn, ...] = ()
    summary: SessionSummary | None = None
    profile: ProfileDocument | None = None
    episodic: tuple[EpisodicEvent, ...] = ()
    layer_status: Mapping[str, MemoryStatus] = field(default_factory=dict)
    overall_status: MemoryStatus = MemoryStatus.OK
    errors: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "working", tuple(self.working))
        object.__setattr__(self, "episodic", tuple(self.episodic))
        object.__setattr__(self, "overall_status", MemoryStatus(self.overall_status))
        object.__setattr__(self, "layer_status", _freeze_mapping(self.layer_status))
        object.__setattr__(self, "errors", _freeze_mapping(self.errors))

    def to_dict(self) -> dict[str, Any]:
        return {
            "plan": self.plan.to_dict(),
            "working_count": len(self.working),
            "summary_available": self.summary is not None,
            "profile_available": self.profile is not None,
            "episodic_count": len(self.episodic),
            "layer_status": {key: str(value) for key, value in self.layer_status.items()},
            "overall_status": self.overall_status.value,
            "errors": dict(self.errors),
        }


@dataclass(frozen=True, slots=True)
class MemoryCandidate:
    """A proposed durable memory before policy and consolidation."""

    kind: MemoryCandidateKind
    payload: Mapping[str, Any]
    confidence: float = 0.0
    source_event_ids: tuple[str, ...] = ()
    candidate_id: str | None = None
    contains_sensitive_data: bool = False

    def __post_init__(self) -> None:
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("candidate confidence must be between 0 and 1")
        object.__setattr__(self, "kind", MemoryCandidateKind(self.kind))
        object.__setattr__(self, "payload", _freeze_mapping(self.payload))
        object.__setattr__(self, "source_event_ids", tuple(str(item) for item in self.source_event_ids))


@dataclass(frozen=True, slots=True)
class MemoryWriteRequest:
    """Input to post-run memory writing, independent of Runtime internals."""

    user_id: str
    session_id: str
    turns: tuple[WorkingTurn, ...] = ()
    source_event_ids: tuple[str, ...] = ()
    run_status: str = "completed"
    allow_durable_extraction: bool = False
    covered_event_seq: int = 0

    def __post_init__(self) -> None:
        if not self.user_id.strip():
            raise ValueError("user_id must not be empty")
        if not self.session_id.strip():
            raise ValueError("session_id must not be empty")
        if self.covered_event_seq < 0:
            raise ValueError("covered_event_seq must not be negative")
        object.__setattr__(self, "turns", tuple(self.turns))
        object.__setattr__(self, "source_event_ids", tuple(str(item) for item in self.source_event_ids))


@dataclass(frozen=True, slots=True)
class MemoryWriteResult:
    """Structured post-run write outcome; failures need not fail the Run."""

    overall_status: MemoryStatus
    layer_status: Mapping[str, MemoryStatus] = field(default_factory=dict)
    written_counts: Mapping[str, int] = field(default_factory=dict)
    errors: Mapping[str, str] = field(default_factory=dict)
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "overall_status", MemoryStatus(self.overall_status))
        object.__setattr__(self, "layer_status", _freeze_mapping(self.layer_status))
        object.__setattr__(self, "written_counts", _freeze_mapping(self.written_counts))
        object.__setattr__(self, "errors", _freeze_mapping(self.errors))
        object.__setattr__(self, "details", _freeze_mapping(self.details))

    def to_dict(self) -> dict[str, Any]:
        return {
            "overall_status": self.overall_status.value,
            "layer_status": {key: str(value) for key, value in self.layer_status.items()},
            "written_counts": dict(self.written_counts),
            "errors": dict(self.errors),
            "details": dict(self.details),
        }
