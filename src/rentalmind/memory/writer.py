"""Post-run orchestration for the four Memory write paths."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Sequence
from datetime import datetime, timezone
from typing import Any

from .compaction import DeterministicSummaryCompactor
from .config import MemoryConfig
from .consolidation import DefaultMemoryConsolidator
from .contracts import (
    MemoryCandidateExtractor,
    MemoryConsolidator,
    MemoryWriter,
    SummaryCompactor,
)
from .extraction import RuleBasedMemoryCandidateExtractor
from .models import (
    EpisodicEvent,
    MemoryCandidateKind,
    MemoryStatus,
    MemoryWriteRequest,
    MemoryWriteResult,
    ProfileDocument,
    SessionSummary,
    WorkingTurn,
)
from .repository import MemoryStores


class DefaultMemoryWriter:
    """Write Memory after a Run without owning a second Runtime loop."""

    def __init__(
        self,
        stores: MemoryStores,
        *,
        config: MemoryConfig | None = None,
        compactor: SummaryCompactor | None = None,
        extractor: MemoryCandidateExtractor | None = None,
        consolidator: MemoryConsolidator | None = None,
    ) -> None:
        self.stores = stores
        self.config = config or MemoryConfig()
        self.compactor = compactor or DeterministicSummaryCompactor(
            max_chars=self.config.summary_max_chars
        )
        self.extractor = extractor or RuleBasedMemoryCandidateExtractor()
        self.consolidator = consolidator or DefaultMemoryConsolidator()

    async def write(self, request: MemoryWriteRequest) -> MemoryWriteResult:
        statuses: dict[str, MemoryStatus] = {
            "working": MemoryStatus.SKIPPED,
            "summary": MemoryStatus.SKIPPED,
            "profile": MemoryStatus.SKIPPED,
            "episodic": MemoryStatus.SKIPPED,
        }
        counts: dict[str, int] = {key: 0 for key in statuses}
        errors: dict[str, str] = {}
        details: dict[str, Any] = {}

        if request.turns:
            statuses["working"], counts["working"], error = await self._append_working(request)
            if error:
                errors["working"] = error
        else:
            statuses["working"] = MemoryStatus.SKIPPED

        if statuses["working"] in {MemoryStatus.OK, MemoryStatus.PARTIAL}:
            (
                statuses["summary"],
                counts["summary"],
                summary_details,
                error,
            ) = await self._maybe_compact(request)
            if summary_details:
                details["summary"] = summary_details
            if error:
                errors["summary"] = error

        if (
            request.allow_durable_extraction
            and request.run_status == "completed"
            and request.user_id != "anonymous"
        ):
            durable = await self._write_durable(
                request,
                statuses=statuses,
                counts=counts,
            )
            errors.update(durable[0])
            details.update(durable[1])
        else:
            statuses["profile"] = MemoryStatus.SKIPPED
            statuses["episodic"] = MemoryStatus.SKIPPED

        return MemoryWriteResult(
            overall_status=self._overall_status(statuses),
            layer_status=statuses,
            written_counts=counts,
            errors=errors,
            details=details,
        )

    async def _append_working(
        self,
        request: MemoryWriteRequest,
    ) -> tuple[MemoryStatus, int, str | None]:
        written = 0
        for turn in request.turns:
            try:
                await self._call(
                    self.stores.working.append(
                        user_id=request.user_id,
                        session_id=request.session_id,
                        turn=turn,
                    )
                )
                written += 1
            except Exception as exc:  # noqa: BLE001 - backend boundary
                status = MemoryStatus.PARTIAL if written else MemoryStatus.UNAVAILABLE
                return status, written, type(exc).__name__
        return MemoryStatus.OK, written, None

    async def _maybe_compact(
        self,
        request: MemoryWriteRequest,
    ) -> tuple[MemoryStatus, int, dict[str, Any], str | None]:
        try:
            recent = await self._call(
                self.stores.working.read_recent(
                    user_id=request.user_id,
                    session_id=request.session_id,
                    limit=self.config.working_max_items,
                )
            )
        except Exception as exc:  # noqa: BLE001 - backend boundary
            return MemoryStatus.UNAVAILABLE, 0, {}, type(exc).__name__

        threshold = min(self.config.working_compaction_threshold, self.config.working_max_items)
        if len(recent) < threshold:
            return MemoryStatus.SKIPPED, 0, {}, None

        try:
            previous = await self._call(
                self.stores.summary.get(
                    user_id=request.user_id,
                    session_id=request.session_id,
                )
            )
            summary = await self._call(
                self.compactor.compact(
                    session_id=request.session_id,
                    previous=previous,
                    turns=recent,
                    covered_event_seq=request.covered_event_seq,
                )
            )
            await self._call(
                self.stores.summary.upsert(
                    user_id=request.user_id,
                    summary=summary,
                )
            )
            keep = min(
                self.config.working_keep_after_compaction,
                max(0, threshold - 1),
            )
            await self._call(
                self.stores.working.trim(
                    user_id=request.user_id,
                    session_id=request.session_id,
                    keep=keep,
                )
            )
            return (
                MemoryStatus.OK,
                1,
                {
                    "session_id": summary.session_id,
                    "version": summary.version,
                    "covered_event_seq": summary.covered_event_seq,
                    "summary_length": len(summary.summary),
                },
                None,
            )
        except Exception as exc:  # noqa: BLE001 - preserve old Working data
            return MemoryStatus.UNAVAILABLE, 0, {}, type(exc).__name__

    async def _write_durable(
        self,
        request: MemoryWriteRequest,
        *,
        statuses: dict[str, MemoryStatus],
        counts: dict[str, int],
    ) -> tuple[dict[str, str], dict[str, Any]]:
        errors: dict[str, str] = {}
        details: dict[str, Any] = {}
        try:
            candidates = tuple(await self._call(self.extractor.extract(request)))
        except Exception as exc:  # noqa: BLE001 - extractor boundary
            statuses["profile"] = MemoryStatus.UNAVAILABLE
            statuses["episodic"] = MemoryStatus.UNAVAILABLE
            errors["durable_extraction"] = type(exc).__name__
            return errors, details

        if not candidates:
            statuses["profile"] = MemoryStatus.SKIPPED
            statuses["episodic"] = MemoryStatus.SKIPPED
            return errors, details

        existing_profile: ProfileDocument | None = None
        try:
            existing_profile = await self._call(
                self.stores.profile.get(user_id=request.user_id)
            )
        except Exception as exc:  # noqa: BLE001 - profile boundary
            statuses["profile"] = MemoryStatus.UNAVAILABLE
            errors["profile"] = type(exc).__name__

        try:
            accepted = tuple(
                self.consolidator.consolidate(
                    existing_profile=existing_profile,
                    existing_events=(),
                    candidates=candidates,
                )
            )
        except Exception as exc:  # noqa: BLE001 - policy boundary
            statuses["profile"] = MemoryStatus.UNAVAILABLE
            statuses["episodic"] = MemoryStatus.UNAVAILABLE
            errors["consolidation"] = type(exc).__name__
            return errors, details

        profile_candidates = tuple(
            candidate for candidate in accepted if candidate.kind is MemoryCandidateKind.PROFILE
        )
        episodic_candidates = tuple(
            candidate for candidate in accepted if candidate.kind is MemoryCandidateKind.EPISODIC
        )

        if profile_candidates and statuses["profile"] is not MemoryStatus.UNAVAILABLE:
            try:
                profile = self._merge_profile(
                    request,
                    existing_profile,
                    profile_candidates,
                )
                if profile is not None:
                    await self._call(self.stores.profile.upsert(profile))
                    counts["profile"] = 1
                    statuses["profile"] = MemoryStatus.OK
                    details["profile"] = {
                        "user_id": request.user_id,
                        "version": profile.version,
                        "updated_count": 1,
                    }
                else:
                    statuses["profile"] = MemoryStatus.SKIPPED
            except Exception as exc:  # noqa: BLE001 - profile boundary
                statuses["profile"] = MemoryStatus.UNAVAILABLE
                errors["profile"] = type(exc).__name__
        else:
            statuses["profile"] = (
                MemoryStatus.SKIPPED
                if statuses["profile"] is not MemoryStatus.UNAVAILABLE
                else statuses["profile"]
            )

        if episodic_candidates:
            event_ids: list[str] = []
            try:
                for candidate in episodic_candidates:
                    event = self._episodic_event(request, candidate)
                    await self._call(self.stores.episodic.add(event))
                    event_ids.append(event.event_id)
                    counts["episodic"] += 1
                statuses["episodic"] = MemoryStatus.OK
                details["episodic"] = {
                    "event_ids": tuple(event_ids),
                    "user_id": request.user_id,
                    "session_id": request.session_id,
                }
            except Exception as exc:  # noqa: BLE001 - episodic boundary
                statuses["episodic"] = MemoryStatus.PARTIAL if event_ids else MemoryStatus.UNAVAILABLE
                errors["episodic"] = type(exc).__name__
                if event_ids:
                    details["episodic"] = {
                        "event_ids": tuple(event_ids),
                        "user_id": request.user_id,
                        "session_id": request.session_id,
                    }
        else:
            statuses["episodic"] = MemoryStatus.SKIPPED
        return errors, details

    def _merge_profile(
        self,
        request: MemoryWriteRequest,
        existing: ProfileDocument | None,
        candidates: Sequence[Any],
    ) -> ProfileDocument | None:
        preferences = list(existing.preferences if existing else ())
        source_ids = list(existing.source_event_ids if existing else ())
        for candidate in candidates:
            preference = candidate.payload.get("preference")
            removal = candidate.payload.get("remove_preference")
            if isinstance(removal, str) and removal in preferences:
                preferences.remove(removal)
            if isinstance(preference, str) and preference not in preferences:
                preferences.append(preference)
            source_ids.extend(candidate.source_event_ids)
        preferences = list(dict.fromkeys(preferences))
        source_ids = list(dict.fromkeys(source_ids))
        if existing is not None and tuple(preferences) == existing.preferences:
            return None
        return ProfileDocument(
            user_id=request.user_id,
            preferences=tuple(preferences),
            entities=(existing.entities if existing else {}),
            version=(existing.version + 1 if existing else 1),
            updated_at=datetime.now(timezone.utc),
            source_event_ids=tuple(source_ids),
        )

    @staticmethod
    def _episodic_event(request: MemoryWriteRequest, candidate: Any) -> EpisodicEvent:
        payload = dict(candidate.payload)
        return EpisodicEvent(
            event_id=candidate.candidate_id or f"memory-{request.session_id}",
            user_id=request.user_id,
            session_id=request.session_id,
            event_type=str(payload.pop("event_type", "conversation_event")),
            payload=payload,
            listing_id=(str(payload["listing_id"]) if payload.get("listing_id") is not None else None),
            action=(str(payload["action"]) if payload.get("action") is not None else None),
            reason=(str(payload["reason"]) if payload.get("reason") is not None else None),
            source_event_id=(candidate.source_event_ids[0] if candidate.source_event_ids else None),
        )

    async def _call(self, operation: Awaitable[Any]) -> Any:
        return await asyncio.wait_for(
            operation,
            timeout=self.config.write_timeout_seconds,
        )

    @staticmethod
    def _overall_status(statuses: dict[str, MemoryStatus]) -> MemoryStatus:
        active = [status for status in statuses.values() if status is not MemoryStatus.SKIPPED]
        if not active:
            return MemoryStatus.SKIPPED
        if all(status is MemoryStatus.UNAVAILABLE for status in active):
            return MemoryStatus.UNAVAILABLE
        if any(status in {MemoryStatus.UNAVAILABLE, MemoryStatus.PARTIAL, MemoryStatus.INVALID} for status in active):
            return MemoryStatus.PARTIAL
        return MemoryStatus.OK

