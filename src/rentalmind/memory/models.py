"""Data exchanged by the four memory layers."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Mapping

from ..runtime.messages import MessageContent


class MemoryLayer(StrEnum):
    WORKING = "working"
    SUMMARY = "summary"
    PROFILE = "profile"
    EPISODIC = "episodic"


class EpisodicScope(StrEnum):
    NONE = "none"
    SESSION = "session"
    USER = "user"


class MemoryStatus(StrEnum):
    OK = "ok"
    SKIPPED = "skipped"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"
    INVALID = "invalid"


class MemoryCandidateKind(StrEnum):
    PROFILE = "profile"
    EPISODIC = "episodic"


class MemoryRecordStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    ARCHIVED = "archived"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _freeze_mapping(value: Mapping[str, Any] | None) -> Mapping[str, Any]:
    return MappingProxyType(dict(value or {}))


def _decode_date(row, key):
    return datetime.fromisoformat(row[key]) if isinstance(row[key], str) else row[key]


def _require_scope(user_id, session_id):
    if not user_id.strip() or not session_id.strip():
        raise ValueError("user_id and session_id must not be empty")


def _data(obj, **converted):
    return {field.name: converted.get(field.name, getattr(obj, field.name)) for field in fields(obj)}


@dataclass(frozen=True, slots=True)
class WorkingTurn:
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

    def to_dict(self):
        return _data(self, metadata=dict(self.metadata), timestamp=self.timestamp.isoformat())

    @classmethod
    def from_dict(cls, value):
        return cls(**{**value, "timestamp": _decode_date(value, "timestamp")})


@dataclass(frozen=True, slots=True)
class SessionSummary:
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
        object.__setattr__(self, "source_event_ids", tuple(self.source_event_ids))

    def to_dict(self):
        return _data(self, updated_at=self.updated_at.isoformat(), source_event_ids=list(self.source_event_ids))

    @classmethod
    def from_dict(cls, value):
        return cls(**{**value, "updated_at": _decode_date(value, "updated_at")})


@dataclass(frozen=True, slots=True)
class ProfileItem:
    item_id: str
    key: str
    value: Any
    category: str
    status: MemoryRecordStatus = MemoryRecordStatus.ACTIVE
    version: int = 1
    superseded_by: str | None = None
    updated_at: str = field(default_factory=lambda: _utc_now().isoformat())
    source_event_ids: tuple[str, ...] = ()

    def to_dict(self):
        return {**asdict(self), "status": self.status.value}

    @classmethod
    def from_dict(cls, value):
        return cls(**{**value, "status": MemoryRecordStatus(value["status"]),
                      "source_event_ids": tuple(value.get("source_event_ids", ()))})


@dataclass(frozen=True, slots=True)
class ProfileDocument:
    user_id: str
    items: tuple[ProfileItem, ...] = ()
    version: int = 1

    def to_dict(self):
        return {"user_id": self.user_id, "version": self.version,
                "items": [item.to_dict() for item in self.items]}

    @classmethod
    def from_dict(cls, value):
        return cls(value["user_id"], tuple(ProfileItem.from_dict(i) for i in value["items"]), value["version"])


@dataclass(frozen=True, slots=True)
class EpisodicEvent:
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
    score: float | None = None

    def __post_init__(self) -> None:
        _require_scope(self.user_id, self.session_id)
        if not self.event_id.strip() or not self.event_type.strip():
            raise ValueError("event_id and event_type must not be empty")
        object.__setattr__(self, "payload", _freeze_mapping(self.payload))

    def to_dict(self):
        return _data(self, payload=dict(self.payload), status=self.status.value, created_at=self.created_at.isoformat())

    @classmethod
    def from_dict(cls, value):
        return cls(**{**value, "created_at": _decode_date(value, "created_at"),
                      "status": MemoryRecordStatus(value.get("status", "active"))})


@dataclass(frozen=True, slots=True)
class MemoryQuery:
    user_id: str
    session_id: str
    query_text: str = ""

    def __post_init__(self) -> None:
        _require_scope(self.user_id, self.session_id)


@dataclass(frozen=True, slots=True)
class MemoryQueryPlan:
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
        _require_scope(self.user_id, self.session_id)
        object.__setattr__(self, "episodic_scope", EpisodicScope(self.episodic_scope))
        if self.max_working_items < 0 or self.max_episodic_items < 0:
            raise ValueError("memory limits must not be negative")
        object.__setattr__(self, "filters", _freeze_mapping(self.filters))

    def to_dict(self):
        return _data(self, episodic_scope=self.episodic_scope.value, filters=dict(self.filters))


@dataclass(frozen=True, slots=True)
class MemoryReadResult:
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
    user_id: str
    session_id: str
    turns: tuple[WorkingTurn, ...] = ()
    source_event_ids: tuple[str, ...] = ()
    run_status: str = "completed"
    allow_durable_extraction: bool = False
    covered_event_seq: int = 0
    working_offset: int = 0

    def __post_init__(self) -> None:
        _require_scope(self.user_id, self.session_id)
        if self.covered_event_seq < 0 or not 0 <= self.working_offset <= len(self.turns):
            raise ValueError("Invalid Working write boundary")
        object.__setattr__(self, "turns", tuple(self.turns))
        object.__setattr__(self, "source_event_ids", tuple(str(item) for item in self.source_event_ids))


@dataclass(frozen=True, slots=True)
class MemoryWriteResult:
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

    def to_dict(self):
        return _data(self, overall_status=self.overall_status.value, layer_status=dict(self.layer_status),
                     written_counts=dict(self.written_counts), errors=dict(self.errors), details=dict(self.details))
