"""Serializable snapshot model for resumable Runtime Runs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class SessionSnapshot:
    """A derived checkpoint of a RunState.

    The name follows the frozen architecture contract.  The snapshot is keyed
    by ``run_id`` because it contains one recoverable RunState; the session to
    active-run mapping is a separate, rebuildable index.
    """

    schema_version: int
    run_id: str
    session_id: str
    user_id: str
    state: dict[str, Any]
    last_event_seq: int
    state_hash: str
    updated_at: datetime

    def __post_init__(self) -> None:
        if self.schema_version <= 0:
            raise ValueError("snapshot schema_version must be positive")
        if not self.run_id.strip() or not self.session_id.strip():
            raise ValueError("snapshot run_id/session_id must not be empty")
        if not self.user_id.strip():
            raise ValueError("snapshot user_id must not be empty")
        if self.last_event_seq < 0:
            raise ValueError("snapshot last_event_seq must not be negative")
        if not self.state_hash.strip():
            raise ValueError("snapshot state_hash must not be empty")

    @classmethod
    def now(
        cls,
        *,
        run_id: str,
        session_id: str,
        user_id: str,
        state: dict[str, Any],
        last_event_seq: int,
        state_hash: str,
        schema_version: int = 1,
    ) -> "SessionSnapshot":
        return cls(
            schema_version=schema_version,
            run_id=run_id,
            session_id=session_id,
            user_id=user_id,
            state=state,
            last_event_seq=last_event_seq,
            state_hash=state_hash,
            updated_at=datetime.now(timezone.utc),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "session_id": self.session_id,
            "user_id": self.user_id,
            "state": self.state,
            "last_event_seq": self.last_event_seq,
            "state_hash": self.state_hash,
            "updated_at": self.updated_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "SessionSnapshot":
        raw_time = value.get("updated_at")
        if not isinstance(raw_time, str):
            raise ValueError("snapshot updated_at must be an ISO timestamp")
        updated_at = datetime.fromisoformat(raw_time)
        if updated_at.tzinfo is None:
            updated_at = updated_at.replace(tzinfo=timezone.utc)
        raw_state = value.get("state")
        if not isinstance(raw_state, Mapping):
            raise ValueError("snapshot state must be an object")
        return cls(
            schema_version=int(value.get("schema_version", 0)),
            run_id=str(value.get("run_id", "")),
            session_id=str(value.get("session_id", "")),
            user_id=str(value.get("user_id", "")),
            state=dict(raw_state),
            last_event_seq=int(value.get("last_event_seq", -1)),
            state_hash=str(value.get("state_hash", "")),
            updated_at=updated_at,
        )
