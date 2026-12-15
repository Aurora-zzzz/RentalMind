"""Persistence contracts used by the Runtime recovery boundary.

The EventLog remains the canonical event source.  These small contracts keep
snapshots and the active-run lookup replaceable in tests and in deployments.
The first implementation deliberately uses synchronous methods because the
Runtime reducer and event append boundary are synchronous today.
"""

from __future__ import annotations

from typing import Any, Protocol

from ..events import Event
from .models import SessionSnapshot


class SnapshotStore(Protocol):
    """Store and load a derived RunState snapshot."""

    def save(self, snapshot: SessionSnapshot) -> None:
        """Persist the newest snapshot for a run."""

    def load(self, run_id: str) -> SessionSnapshot | None:
        """Return the latest snapshot, or ``None`` when it does not exist."""


class ActiveRunStore(Protocol):
    """Index the single resumable Run for a user/session pair."""

    def get_active_run(self, *, user_id: str, session_id: str) -> str | None:
        """Return the current waiting Run ID, if one exists."""

    def set_active_run(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
    ) -> None:
        """Point the session at a resumable Run."""

    def clear_active_run(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
    ) -> None:
        """Clear the index only if it still points at ``run_id``."""


class RunLock(Protocol):
    """Short-lived ownership lease for a resumable Run."""

    def acquire(self, run_id: str) -> bool:
        """Claim the Run if no other worker currently owns it."""

    def renew(self, run_id: str) -> bool:
        """Extend the lease only when this process still owns it."""

    def release(self, run_id: str) -> None:
        """Release the lease when execution ends."""


class IdempotencyStore(Protocol):
    """Remember a completed HTTP response for a client request ID."""

    def get(self, key: str) -> dict[str, object] | None:
        """Return the previously stored response, if any."""

    def claim(self, key: str, *, payload_hash: str, pending_ttl: int) -> tuple[str | None, dict | None]:
        """Return the acquired owner token or the existing entry."""

    def put(self, key: str, value: dict[str, object], *, owner: str, payload_hash: str) -> None:
        """Complete the claim if it is still owned by this request."""

    def release(self, key: str, *, owner: str) -> None:
        """Release a pending claim only if the owner still matches."""


class DurableEventLog(Protocol):
    """Structural protocol for the EventLog used by Runtime.

    ``EventLog`` itself remains the in-memory implementation.  A durable
    implementation only needs to preserve the same append/read behavior.
    """

    def append(
        self,
        *,
        run_id: str,
        session_id: str,
        event_type: str,
        payload: dict[str, Any],
        seq: int,
        causation_id: str | None = None,
        correlation_id: str | None = None,
    ) -> Event:
        """Append one event with an optimistic sequence check."""

    def for_run(self, run_id: str) -> tuple[Event, ...]:
        """Read all events for a Run in sequence order."""

    def run_ids(self) -> tuple[str, ...]:
        """List retained Runs for recovery and diagnostics."""
