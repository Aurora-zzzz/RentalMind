"""Redis-backed Runtime event, snapshot, session-index and lock stores.

The adapter intentionally uses the synchronous Redis client because the
Runtime's event boundary is currently synchronous.  All writes are short,
atomic Redis operations; the public contracts remain replaceable so a future
fully-async adapter can be introduced without changing the data model.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from typing import Any

from ..events import Event
from .models import SessionSnapshot

try:  # pragma: no cover - dependency is optional in offline tests
    from redis import Redis
    from redis.exceptions import WatchError
except ImportError:  # pragma: no cover
    Redis = Any  # type: ignore[misc,assignment]

    class WatchError(Exception):
        pass


class RedisEventLog:
    """Append-only EventLog implementation with optimistic sequence checks."""

    def __init__(
        self,
        client: Redis,
        *,
        namespace: str = "rentalmind:runtime",
        retention_seconds: int | None = None,
    ) -> None:
        self.client = client
        self.namespace = namespace.rstrip(":")
        self.retention_seconds = retention_seconds

    def _key(self, run_id: str) -> str:
        return f"{self.namespace}:events:{run_id}"

    @property
    def _run_index_key(self) -> str:
        return f"{self.namespace}:runs"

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
        key = self._key(run_id)
        event = Event(
            event_id=secrets.token_hex(16),
            run_id=run_id,
            session_id=session_id,
            seq=seq,
            type=event_type,
            payload=payload,
            causation_id=causation_id,
            correlation_id=correlation_id,
        )
        encoded = json.dumps(event.to_dict(), ensure_ascii=False, separators=(",", ":"))
        with self.client.pipeline() as pipe:
            while True:
                try:
                    pipe.watch(key)
                    current = int(pipe.llen(key))
                    expected_seq = current + 1
                    if seq != expected_seq:
                        pipe.unwatch()
                        raise ValueError(
                            f"event sequence mismatch for {run_id}: "
                            f"expected {expected_seq}, got {seq}"
                        )
                    pipe.multi()
                    pipe.rpush(key, encoded)
                    pipe.sadd(self._run_index_key, run_id)
                    if self.retention_seconds is not None:
                        pipe.expire(key, self.retention_seconds)
                    pipe.execute()
                    return event
                except WatchError:
                    continue

    def for_run(self, run_id: str) -> tuple[Event, ...]:
        values = self.client.lrange(self._key(run_id), 0, -1)
        result: list[Event] = []
        for value in values:
            if isinstance(value, bytes):
                value = value.decode("utf-8")
            payload = json.loads(value)
            result.append(_event_from_dict(payload))
        return tuple(result)

    def run_ids(self) -> tuple[str, ...]:
        values = self.client.smembers(self._run_index_key)
        result: list[str] = []
        stale: list[str] = []
        for value in values:
            run_id = value.decode("utf-8") if isinstance(value, bytes) else str(value)
            if self.client.exists(self._key(run_id)):
                result.append(run_id)
            else:
                stale.append(run_id)
        if stale:
            # The event key has its own retention TTL.  Remove expired IDs
            # from the secondary index while scanning so startup recovery and
            # observability do not grow without bound.
            self.client.srem(self._run_index_key, *stale)
        return tuple(sorted(result))


class RedisSnapshotStore:
    def __init__(
        self,
        client: Redis,
        *,
        namespace: str = "rentalmind:runtime",
        retention_seconds: int | None = None,
    ) -> None:
        self.client = client
        self.namespace = namespace.rstrip(":")
        self.retention_seconds = retention_seconds

    def _key(self, run_id: str) -> str:
        return f"{self.namespace}:snapshot:{run_id}"

    def save(self, snapshot: SessionSnapshot) -> None:
        key = self._key(snapshot.run_id)
        current = self.load(snapshot.run_id)
        if current is not None and snapshot.last_event_seq < current.last_event_seq:
            raise ValueError("snapshot sequence cannot move backwards")
        self.client.set(
            key,
            json.dumps(snapshot.to_dict(), ensure_ascii=False, separators=(",", ":")),
            ex=self.retention_seconds,
        )

    def load(self, run_id: str) -> SessionSnapshot | None:
        value = self.client.get(self._key(run_id))
        if value is None:
            return None
        if isinstance(value, bytes):
            value = value.decode("utf-8")
        return SessionSnapshot.from_dict(json.loads(value))


class RedisActiveRunStore:
    def __init__(self, client: Redis, *, namespace: str = "rentalmind:runtime") -> None:
        self.client = client
        self.namespace = namespace.rstrip(":")

    def _key(self, user_id: str, session_id: str) -> str:
        digest = hashlib.sha256(f"{user_id}\0{session_id}".encode("utf-8")).hexdigest()
        return f"{self.namespace}:active:{digest}"

    def get_active_run(self, *, user_id: str, session_id: str) -> str | None:
        value = self.client.get(self._key(user_id, session_id))
        if isinstance(value, bytes):
            return value.decode("utf-8")
        return value

    def set_active_run(self, *, user_id: str, session_id: str, run_id: str) -> None:
        self.client.set(self._key(user_id, session_id), run_id)

    def clear_active_run(self, *, user_id: str, session_id: str, run_id: str) -> None:
        key = self._key(user_id, session_id)
        with self.client.pipeline() as pipe:
            while True:
                try:
                    pipe.watch(key)
                    current = pipe.get(key)
                    if current is not None and current != run_id and current != run_id.encode():
                        pipe.unwatch()
                        return
                    pipe.multi()
                    pipe.delete(key)
                    pipe.execute()
                    return
                except WatchError:
                    continue


class RedisRunLock:
    """Lease lock for one Run so only one HTTP request can resume it."""

    _release_script = """
    if redis.call('get', KEYS[1]) == ARGV[1] then
        return redis.call('del', KEYS[1])
    else
        return 0
    end
    """
    _renew_script = """
    if redis.call('get', KEYS[1]) == ARGV[1] then
        return redis.call('expire', KEYS[1], ARGV[2])
    else
        return 0
    end
    """

    def __init__(
        self,
        client: Redis,
        *,
        namespace: str = "rentalmind:runtime",
        ttl_seconds: int = 60,
    ) -> None:
        self.client = client
        self.namespace = namespace.rstrip(":")
        self.ttl_seconds = ttl_seconds
        self._tokens: dict[str, str] = {}

    def _key(self, run_id: str) -> str:
        return f"{self.namespace}:lock:{run_id}"

    def acquire(self, run_id: str) -> bool:
        token = secrets.token_urlsafe(18)
        acquired = self.client.set(
            self._key(run_id),
            token,
            nx=True,
            ex=self.ttl_seconds,
        )
        if acquired:
            self._tokens[run_id] = token
        return bool(acquired)

    def release(self, run_id: str) -> None:
        token = self._tokens.pop(run_id, None)
        if token is not None:
            self.client.eval(self._release_script, 1, self._key(run_id), token)

    def renew(self, run_id: str) -> bool:
        """Extend the lease only if the owner token still matches."""

        token = self._tokens.get(run_id)
        if token is None:
            return False
        renewed = self.client.eval(
            self._renew_script,
            1,
            self._key(run_id),
            token,
            str(self.ttl_seconds),
        )
        return bool(renewed)


class RedisIdempotencyStore:
    _complete_script = """
    local current = redis.call('get', KEYS[1])
    if not current then
        return 0
    end
    local expected = cjson.decode(current)
    if expected['__status'] ~= 'pending' or expected['__owner'] ~= ARGV[1] then
        return 0
    end
    redis.call('set', KEYS[1], ARGV[2], 'EX', ARGV[3])
    return 1
    """

    def __init__(
        self,
        client: Redis,
        *,
        namespace: str = "rentalmind:runtime",
        retention_seconds: int = 24 * 3600,
    ) -> None:
        self.client = client
        self.namespace = namespace.rstrip(":")
        self.retention_seconds = retention_seconds
        self._owners: dict[str, str] = {}

    def _key(self, key: str) -> str:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return f"{self.namespace}:idempotency:{digest}"

    def get(self, key: str) -> dict[str, object] | None:
        value = self.client.get(self._key(key))
        if value is None:
            return None
        if isinstance(value, bytes):
            value = value.decode("utf-8")
        decoded = json.loads(value)
        return dict(decoded) if isinstance(decoded, dict) else None

    def claim(self, key: str) -> dict[str, object] | None:
        """Atomically create a pending claim for the first concurrent request."""

        redis_key = self._key(key)
        owner = secrets.token_urlsafe(18)
        pending = json.dumps(
            {"__status": "pending", "__owner": owner},
            separators=(",", ":"),
        )
        claimed = self.client.set(
            redis_key,
            pending,
            ex=self.retention_seconds,
            nx=True,
        )
        if claimed:
            self._owners[key] = owner
            return None
        return self.get(key)

    def put(self, key: str, value: dict[str, object]) -> None:
        redis_key = self._key(key)
        owner = self._owners.pop(key, None)
        if owner is None:
            return
        self.client.eval(
            self._complete_script,
            1,
            redis_key,
            owner,
            json.dumps(value, ensure_ascii=False, separators=(",", ":")),
            str(self.retention_seconds),
        )


def _event_from_dict(value: dict[str, Any]) -> Event:
    from datetime import datetime, timezone

    occurred_at = datetime.fromisoformat(str(value["occurred_at"]))
    if occurred_at.tzinfo is None:
        occurred_at = occurred_at.replace(tzinfo=timezone.utc)
    return Event(
        event_id=str(value["event_id"]),
        run_id=str(value["run_id"]),
        session_id=str(value["session_id"]),
        seq=int(value["seq"]),
        type=str(value["type"]),
        payload=dict(value.get("payload", {})),
        schema_version=int(value.get("schema_version", 1)),
        occurred_at=occurred_at,
        causation_id=value.get("causation_id"),
        correlation_id=value.get("correlation_id"),
    )


__all__ = [
    "RedisActiveRunStore",
    "RedisEventLog",
    "RedisIdempotencyStore",
    "RedisRunLock",
    "RedisSnapshotStore",
]
