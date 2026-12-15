"""Local implementations of the four store contracts."""

import json
from dataclasses import replace
from ..embeddings import cosine_similarity
from time import monotonic

from ..models import EpisodicScope, MemoryRecordStatus
from ..repository import MemoryStores


class _Sessions:
    def __init__(self, ttl):
        self.rows = {}
        self.ttl = ttl

    def _get(self, scope, fallback=None):
        expires, value = self.rows.get(scope, (0, fallback))
        if expires <= monotonic():
            self.rows.pop(scope, None)
            return fallback
        return value

    def _set(self, scope, value):
        self.rows[scope] = monotonic() + self.ttl, value

    async def delete(self, *, user_id, session_id):
        self.rows.pop((user_id, session_id), None)

    async def delete_user(self, *, user_id):
        for key in tuple(self.rows):
            if key[0] == user_id:
                self.rows.pop(key)


class InMemoryWorkingMemoryStore(_Sessions):
    def __init__(self, config):
        super().__init__(config.working_ttl_seconds)
        self.limit = config.working_max_items

    async def append(self, *, user_id, session_id, turn):
        key = user_id, session_id
        turns = self._get(key, ())
        if turn.source_event_id and any(item.source_event_id == turn.source_event_id for item in turns):
            return
        self._set(key, (*turns, turn)[-self.limit:])

    async def read_recent(self, *, user_id, session_id, limit):
        return self._get((user_id, session_id), ())[-limit:] if limit > 0 else ()

    async def trim(self, *, user_id, session_id, covered_ids):
        key = user_id, session_id
        self._set(key, tuple(item for item in self._get(key, ()) if item.source_event_id not in covered_ids))


class InMemorySummaryMemoryStore(_Sessions):
    def __init__(self, config):
        super().__init__(config.summary_ttl_seconds)

    async def get(self, *, user_id, session_id):
        return self._get((user_id, session_id))

    async def upsert(self, *, user_id, summary):
        key = user_id, summary.session_id
        current = self._get(key)
        if current is not None and current.version >= summary.version:
            return False
        self._set(key, summary)
        return True


class InMemoryProfileMemoryStore:
    def __init__(self):
        self.rows = {}

    async def get(self, *, user_id):
        return self.rows.get(user_id)

    async def upsert(self, profile):
        current = self.rows.get(profile.user_id)
        if current is None or current.version < profile.version:
            self.rows[profile.user_id] = profile

    async def delete(self, *, user_id):
        self.rows.pop(user_id, None)


class InMemoryEpisodicMemoryStore:
    def __init__(self, provider, threshold=0):
        self.provider, self.threshold = provider, threshold
        self.rows = {}

    async def add(self, event):
        key = event.user_id, event.session_id, event.event_id
        if key not in self.rows:
            vector, = await self.provider.embed_documents((
                json.dumps(dict(event.payload), ensure_ascii=False) + " " + (event.reason or ""),))
            self.rows.setdefault(key, (event, vector))

    async def query(self, plan, query):
        if plan.episodic_scope is EpisodicScope.NONE:
            return ()
        query_vector = await self.provider.embed_query(query.query_text) if query.query_text else None
        scoped = plan.episodic_scope is EpisodicScope.SESSION or plan.user_id == "anonymous"
        rows = [replace(event, score=cosine_similarity(query_vector, vector) if query_vector else None)
                for event, vector in self.rows.values()
                if event.user_id == plan.user_id and (not scoped or event.session_id == plan.session_id)
                and event.status is MemoryRecordStatus.ACTIVE
                and all(getattr(event, key, None) == value for key, value in plan.filters.items()
                        if key not in {"user_id", "session_id", "status"})]
        rows.sort(key=lambda event: (event.score or 0, event.created_at), reverse=True)
        return tuple(event for event in rows if event.score is None or event.score >= self.threshold)[:plan.max_episodic_items]

    async def delete_user(self, *, user_id):
        for key in tuple(self.rows):
            if key[0] == user_id:
                self.rows.pop(key)


def local_stores(config, provider):
    return MemoryStores(InMemoryWorkingMemoryStore(config), InMemorySummaryMemoryStore(config),
                        InMemoryProfileMemoryStore(), InMemoryEpisodicMemoryStore(provider, config.episodic_threshold(provider.provider_name)))
