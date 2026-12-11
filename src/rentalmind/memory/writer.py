"""Bounded post-run writes, with independent failure handling for each layer."""

import asyncio
import logging

from ..context.summarizer import DeterministicContextSummaryClient, LLMContextSummaryClient
from .compaction import IncrementalSummaryCompactor
from .config import MemoryConfig
from .consolidation import consolidate_profile, identity
from .extraction import LLMMemoryCandidateExtractor, contains_pii
from .models import EpisodicEvent, MemoryCandidateKind, MemoryStatus, MemoryWriteResult

logger = logging.getLogger(__name__)


class DefaultMemoryWriter:
    def __init__(self, stores, *, config=None, llm=None, compactor=None, extractor=None):
        self.stores = stores
        self.config = config or MemoryConfig()
        self.compactor = compactor or IncrementalSummaryCompactor(
            LLMContextSummaryClient(llm) if llm else DeterministicContextSummaryClient(), self.config)
        self.extractor = extractor or (LLMMemoryCandidateExtractor(llm) if llm else None)

    async def _call(self, op):
        return await asyncio.wait_for(op, self.config.write_timeout_seconds)

    async def write(self, request):
        scope = {"user_id": request.user_id, "session_id": request.session_id}
        counts, details, errors = {}, {}, {}
        async def record(layer, op):
            try:
                counts[layer] = await self._call(op)
            except Exception as exc:
                errors[layer] = type(exc).__name__

        async def working():
            for turn in request.turns[request.working_offset:]:
                await self.stores.working.append(turn=turn, **scope)
            return len(request.turns) - request.working_offset

        async def summary():
            recent = await self.stores.working.read_recent(limit=self.config.working_max_items, **scope)
            if len(recent) < self.config.working_compaction_threshold:
                return 0
            previous = await self.stores.summary.get(**scope)
            covered = tuple(turn for turn in recent[:max(0, len(recent)-self.config.working_keep_after_compaction)]
                            if turn.source_event_id)
            if not covered:
                return 0
            old_ids = set(previous.source_event_ids if previous else ())
            fresh = tuple(turn for turn in covered if turn.source_event_id not in old_ids)
            ids = tuple(turn.source_event_id for turn in covered)
            if fresh:
                saved = await self.compactor.compact(
                    session_id=request.session_id, previous=previous, turns=fresh,
                    covered_event_seq=fresh[-1].metadata.get("event_seq", request.covered_event_seq),
                )
                written = await self.stores.summary.upsert(user_id=request.user_id, summary=saved)
                if not written:
                    return 0
                details["summary"] = {"version": saved.version, "covered_event_seq": saved.covered_event_seq}
            await self.stores.working.trim(covered_ids=ids, **scope)
            return int(bool(fresh))

        await record("working", working())
        await record("summary", summary())
        if (self.extractor and request.allow_durable_extraction and request.run_status == "completed"
                and request.user_id != "anonymous"):
            current = None
            try:
                current = await self._call(self.stores.profile.get(user_id=request.user_id))
            except Exception as exc:
                errors["profile"] = type(exc).__name__
            try:
                candidates = await self._call(self.extractor.extract(request, profile=current))
            except Exception as exc:
                error_type = type(exc).__name__
                logger.warning("memory_extract failed (%s); skipping profile and episodic writes", error_type)
                details["memory_extract"] = {"error_type": error_type}
                errors.update(profile=error_type, episodic=error_type)
                candidates = ()
            async def profile():
                updated = consolidate_profile(request.user_id, current, (
                    item for item in candidates if item.kind == MemoryCandidateKind.PROFILE))
                if updated:
                    await self.stores.profile.upsert(updated)
                    details["profile"] = {"version": updated.version}
                return int(updated is not None)

            async def episodic():
                event_ids = []
                for item in candidates:
                    row = dict(item.payload)
                    if (item.kind != MemoryCandidateKind.EPISODIC or contains_pii(row)
                            or item.confidence < .7 or item.contains_sensitive_data):
                        continue
                    source = item.source_event_ids[-1] if item.source_event_ids else None
                    event = EpisodicEvent(
                        identity(request.user_id, request.session_id, source, row.get("event_type"),
                                 row.get("listing_id"), row.get("action"), row.get("summary")),
                        request.user_id, request.session_id, row["event_type"], {"summary": row["summary"]},
                        listing_id=row.get("listing_id"), action=row.get("action"), reason=row.get("reason"),
                        source_event_id=source,
                    )
                    await self.stores.episodic.add(event)
                    event_ids.append(event.event_id)
                if event_ids:
                    details["episodic"] = {"event_ids": event_ids}
                return len(event_ids)

            if "profile" not in errors:
                await record("profile", profile())
            if "episodic" not in errors:
                await record("episodic", episodic())

        statuses = {layer: MemoryStatus.UNAVAILABLE if layer in errors else
                    MemoryStatus.OK if counts.get(layer) else MemoryStatus.SKIPPED
                    for layer in ("working", "summary", "profile", "episodic")}
        return MemoryWriteResult(MemoryStatus.PARTIAL if errors else MemoryStatus.OK,
                                 statuses, counts, errors, details)
