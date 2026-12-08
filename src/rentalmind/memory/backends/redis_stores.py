"""Redis adapters for Working and Summary Memory.

The Redis package is imported only when a store is instantiated without an
injected client.  This keeps the provider-neutral core and its unit tests
usable without infrastructure packages or a running Redis server.
"""

from __future__ import annotations

import json
import hashlib
from typing import Any

from ..config import MemoryConfig
from ..models import SessionSummary, WorkingTurn


def _decode(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)


def _redis_client(config: MemoryConfig) -> Any:
    try:
        import redis.asyncio as redis  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - depends on optional package
        raise RuntimeError(
            "Redis memory backend requires the optional 'redis' dependency"
        ) from exc
    return redis.from_url(config.redis_url, decode_responses=True)


class RedisWorkingMemoryStore:
    def __init__(self, *, config: MemoryConfig | None = None, client: Any | None = None) -> None:
        self.config = config or MemoryConfig()
        self.client = client or _redis_client(self.config)

    def key(self, user_id: str, session_id: str) -> str:
        return _scoped_key(self.config.memory_namespace, "working", user_id, session_id)

    def sessions_key(self, user_id: str) -> str:
        return _user_sessions_key(self.config.memory_namespace, "working", user_id)

    async def append(self, *, user_id: str, session_id: str, turn: WorkingTurn) -> None:
        key = self.key(user_id, session_id)
        if turn.source_event_id:
            # A WAITING_USER resume reconstructs the canonical transcript.
            # Source event IDs make the Working write idempotent across that
            # resume and across HTTP retries.
            existing = await self.client.lrange(key, 0, -1)
            for raw in existing:
                try:
                    value = json.loads(_decode(raw))
                except (TypeError, ValueError):
                    continue
                if value.get("source_event_id") == turn.source_event_id:
                    return
        payload = json.dumps(turn.to_dict(), ensure_ascii=False)
        await self.client.sadd(self.sessions_key(user_id), session_id)
        await self.client.rpush(key, payload)
        await self.client.expire(key, self.config.working_ttl_seconds)
        await self.client.expire(self.sessions_key(user_id), self.config.working_ttl_seconds)
        await self.client.ltrim(key, -self.config.working_max_items, -1)

    async def read_recent(self, *, user_id: str, session_id: str, limit: int) -> tuple[WorkingTurn, ...]:
        if limit <= 0:
            return ()
        raw_values = await self.client.lrange(self.key(user_id, session_id), -limit, -1)
        return tuple(WorkingTurn.from_dict(json.loads(_decode(raw))) for raw in raw_values)

    async def trim(self, *, user_id: str, session_id: str, keep: int) -> None:
        key = self.key(user_id, session_id)
        if keep <= 0:
            await self.client.delete(key)
            return
        await self.client.ltrim(key, -keep, -1)

    async def delete(self, *, user_id: str, session_id: str) -> None:
        await self.client.delete(self.key(user_id, session_id))
        await self.client.srem(self.sessions_key(user_id), session_id)

    async def delete_user(self, *, user_id: str) -> None:
        index = self.sessions_key(user_id)
        sessions = await self.client.smembers(index)
        for session_id in sessions:
            await self.client.delete(self.key(user_id, _decode(session_id)))
        await self.client.delete(index)


class RedisSummaryMemoryStore:
    def __init__(self, *, config: MemoryConfig | None = None, client: Any | None = None) -> None:
        self.config = config or MemoryConfig()
        self.client = client or _redis_client(self.config)

    def key(self, user_id: str, session_id: str) -> str:
        return _scoped_key(self.config.memory_namespace, "summary", user_id, session_id)

    def sessions_key(self, user_id: str) -> str:
        return _user_sessions_key(self.config.memory_namespace, "summary", user_id)

    async def get(self, *, user_id: str, session_id: str) -> SessionSummary | None:
        raw = await self.client.get(self.key(user_id, session_id))
        if raw is None:
            return None
        return SessionSummary.from_dict(json.loads(_decode(raw)))

    async def upsert(self, *, user_id: str, summary: SessionSummary) -> None:
        key = self.key(user_id, summary.session_id)
        current = await self.get(user_id=user_id, session_id=summary.session_id)
        if current is not None and summary.version <= current.version:
            return
        payload = json.dumps(summary.to_dict(), ensure_ascii=False)
        await self.client.sadd(self.sessions_key(user_id), summary.session_id)
        await self.client.set(key, payload, ex=self.config.summary_ttl_seconds)
        await self.client.expire(self.sessions_key(user_id), self.config.summary_ttl_seconds)

    async def delete(self, *, user_id: str, session_id: str) -> None:
        await self.client.delete(self.key(user_id, session_id))
        await self.client.srem(self.sessions_key(user_id), session_id)

    async def delete_user(self, *, user_id: str) -> None:
        index = self.sessions_key(user_id)
        sessions = await self.client.smembers(index)
        for session_id in sessions:
            await self.client.delete(self.key(user_id, _decode(session_id)))
        await self.client.delete(index)


def _scoped_key(namespace: str, layer: str, user_id: str, session_id: str) -> str:
    """Encode identity components so delimiter characters cannot collide.

    User/session IDs are API input.  Concatenating them with ``:`` made
    ``("u:a", "b")`` collide with ``("u", "a:b")``.  Keep the human-readable
    layer and namespace, but use a fixed digest for the untrusted identity.
    """

    if "\x00" in user_id or "\x00" in session_id:
        # Keep the existing v2 digest for normal identities while making the
        # otherwise ambiguous delimiter case unambiguous as well.
        identity = json.dumps(
            [user_id, session_id],
            ensure_ascii=True,
            separators=(",", ":"),
        ).encode("ascii")
    else:
        identity = f"{user_id}\0{session_id}".encode("utf-8")
    digest = hashlib.sha256(identity).hexdigest()
    return f"{namespace.rstrip(':')}:{layer}:v2:{digest}"


def _user_sessions_key(namespace: str, layer: str, user_id: str) -> str:
    digest = hashlib.sha256(str(user_id).encode("utf-8")).hexdigest()
    return f"{namespace.rstrip(':')}:{layer}:sessions:v1:{digest}"
