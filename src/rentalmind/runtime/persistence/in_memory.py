"""In-memory persistence doubles and the default local implementation."""

from __future__ import annotations

import secrets
from time import monotonic
from threading import Lock

from ..events import Event, EventLog
from .models import SessionSnapshot


class InMemorySnapshotStore:
    def __init__(self) -> None:
        self._snapshots: dict[str, SessionSnapshot] = {}

    def save(self, snapshot: SessionSnapshot) -> None:
        current = self._snapshots.get(snapshot.run_id)
        if current is not None and snapshot.last_event_seq < current.last_event_seq:
            raise ValueError("snapshot sequence cannot move backwards")
        self._snapshots[snapshot.run_id] = snapshot

    def load(self, run_id: str) -> SessionSnapshot | None:
        return self._snapshots.get(run_id)


class InMemoryActiveRunStore:
    def __init__(self) -> None:
        self._active: dict[tuple[str, str], str] = {}
        self._lock = Lock()

    def get_active_run(self, *, user_id: str, session_id: str) -> str | None:
        with self._lock:
            return self._active.get((user_id, session_id))

    def set_active_run(self, *, user_id: str, session_id: str, run_id: str) -> None:
        with self._lock:
            self._active[(user_id, session_id)] = run_id

    def clear_active_run(self, *, user_id: str, session_id: str, run_id: str) -> None:
        with self._lock:
            if self._active.get((user_id, session_id)) == run_id:
                self._active.pop((user_id, session_id), None)


class InMemoryRunLock:
    """A process-local lock used when Redis persistence is not enabled."""

    def __init__(self) -> None:
        self._locks: dict[str, Lock] = {}
        self._guard = Lock()

    def acquire(self, run_id: str) -> bool:
        with self._guard:
            lock = self._locks.setdefault(run_id, Lock())
        return lock.acquire(blocking=False)

    def release(self, run_id: str) -> None:
        with self._guard:
            lock = self._locks.get(run_id)
        if lock is not None and lock.locked():
            lock.release()

    def renew(self, run_id: str) -> bool:
        """Process-local leases do not expire, but expose the same contract."""

        with self._guard:
            lock = self._locks.get(run_id)
        return bool(lock is not None and lock.locked())


class InMemoryIdempotencyStore:
    def __init__(self) -> None:
        self._values: dict[str, dict[str, object]] = {}
        self._pending_until: dict[str, float] = {}
        self._lock = Lock()

    def _current(self, key):
        deadline = self._pending_until.get(key)
        if deadline is not None and monotonic() >= deadline:
            self._pending_until.pop(key)
            self._values.pop(key)
        return self._values.get(key)

    def get(self, key: str) -> dict[str, object] | None:
        with self._lock:
            value = self._current(key)
            return dict(value) if value is not None else None

    def claim(self, key: str, *, payload_hash: str, pending_ttl: int) -> tuple[str | None, dict | None]:
        with self._lock:
            value = self._current(key)
            if value is not None:
                return None, dict(value)
            owner = secrets.token_urlsafe(18)
            self._values[key] = {"__status": "pending", "__owner": owner, "__payload_hash": payload_hash}
            self._pending_until[key] = monotonic() + pending_ttl
            return owner, None

    def put(self, key: str, value: dict[str, object], *, owner: str, payload_hash: str) -> None:
        with self._lock:
            current = self._current(key)
            if current and current.get("__status") == "pending" and current.get("__owner") == owner:
                self._values[key] = {**value, "__payload_hash": payload_hash}
                self._pending_until.pop(key)

    def release(self, key: str, *, owner: str) -> None:
        with self._lock:
            current = self._current(key)
            if current and current.get("__status") == "pending" and current.get("__owner") == owner:
                self._values.pop(key)
                self._pending_until.pop(key)


__all__ = [
    "EventLog",
    "InMemoryActiveRunStore",
    "InMemoryIdempotencyStore",
    "InMemoryRunLock",
    "InMemorySnapshotStore",
]
