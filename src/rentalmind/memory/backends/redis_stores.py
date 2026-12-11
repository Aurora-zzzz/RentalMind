"""Redis Working and Summary Memory stores."""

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


class _RedisSessions:
    layer: str

    def __init__(self, *, config: MemoryConfig | None = None, client: Any | None = None):
        self.config = config or MemoryConfig()
        self.client = client if client is not None else _redis_client(self.config)

    def key(self, user_id, session_id):
        return _scoped_key(self.config.memory_namespace, self.layer, user_id, session_id)

    def sessions_key(self, user_id):
        return _user_sessions_key(self.config.memory_namespace, self.layer, user_id)

    async def delete(self, *, user_id, session_id):
        await self.client.delete(self.key(user_id, session_id))
        await self.client.srem(self.sessions_key(user_id), session_id)

    async def delete_user(self, *, user_id):
        index = self.sessions_key(user_id)
        for session in await self.client.smembers(index):
            await self.client.delete(self.key(user_id, _decode(session)))
        await self.client.delete(index)


class RedisWorkingMemoryStore(_RedisSessions):
    layer = "working"

    async def append(self, *, user_id, session_id, turn):
        await self.client.eval("""
            if ARGV[1] ~= '' then
                for _, row in ipairs(redis.call('LRANGE', KEYS[1], 0, -1)) do
                    if cjson.decode(row).source_event_id == ARGV[1] then return 0 end
                end
            end
            redis.call('RPUSH', KEYS[1], ARGV[2])
            redis.call('LTRIM', KEYS[1], -tonumber(ARGV[3]), -1)
            redis.call('SADD', KEYS[2], ARGV[4])
            redis.call('EXPIRE', KEYS[1], ARGV[5])
            redis.call('EXPIRE', KEYS[2], ARGV[5])
            return 1
        """, 2, self.key(user_id, session_id), self.sessions_key(user_id),
            turn.source_event_id or "", json.dumps(turn.to_dict(), ensure_ascii=False),
            self.config.working_max_items, session_id, self.config.working_ttl_seconds)

    async def read_recent(self, *, user_id: str, session_id: str, limit: int) -> tuple[WorkingTurn, ...]:
        if limit <= 0:
            return ()
        raw_values = await self.client.lrange(self.key(user_id, session_id), -limit, -1)
        return tuple(WorkingTurn.from_dict(json.loads(_decode(raw))) for raw in raw_values)

    async def trim(self, *, user_id, session_id, covered_ids):
        if covered_ids:
            await self.client.eval("""
                local covered = {}
                for _, id in ipairs(ARGV) do covered[id] = true end
                for _, row in ipairs(redis.call('LRANGE', KEYS[1], 0, -1)) do
                    if covered[cjson.decode(row).source_event_id] then
                        redis.call('LREM', KEYS[1], 0, row)
                    end
                end
                return 1
            """, 1, self.key(user_id, session_id), *covered_ids)

class RedisSummaryMemoryStore(_RedisSessions):
    layer = "summary"

    async def get(self, *, user_id: str, session_id: str) -> SessionSummary | None:
        raw = await self.client.get(self.key(user_id, session_id))
        if raw is None:
            return None
        return SessionSummary.from_dict(json.loads(_decode(raw)))

    async def upsert(self, *, user_id, summary) -> bool:
        return bool(await self.client.eval("""
            local current = redis.call('GET', KEYS[1])
            if current and cjson.decode(current).version >= tonumber(ARGV[1]) then return 0 end
            redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[3])
            redis.call('SADD', KEYS[2], ARGV[4])
            redis.call('EXPIRE', KEYS[2], ARGV[3])
            return 1
        """, 2, self.key(user_id, summary.session_id), self.sessions_key(user_id),
            summary.version, json.dumps(summary.to_dict(), ensure_ascii=False),
            self.config.summary_ttl_seconds, summary.session_id))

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
