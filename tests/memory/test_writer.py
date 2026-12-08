from __future__ import annotations

import asyncio

from rentalmind.memory.config import MemoryConfig
from rentalmind.memory.models import (
    EpisodicEvent,
    MemoryWriteRequest,
    ProfileDocument,
    SessionSummary,
    WorkingTurn,
)
from rentalmind.memory.repository import MemoryStores
from rentalmind.memory.writer import DefaultMemoryWriter


class _Working:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str], list[WorkingTurn]] = {}

    async def append(self, *, user_id, session_id, turn) -> None:
        self.items.setdefault((user_id, session_id), []).append(turn)

    async def read_recent(self, *, user_id, session_id, limit):
        return tuple(self.items.get((user_id, session_id), [])[-limit:])

    async def trim(self, *, user_id, session_id, keep) -> None:
        key = (user_id, session_id)
        self.items[key] = self.items.get(key, [])[-keep:] if keep else []


class _Summary:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str], SessionSummary] = {}

    async def get(self, *, user_id, session_id):
        return self.items.get((user_id, session_id))

    async def upsert(self, *, user_id, summary) -> None:
        self.items[(user_id, summary.session_id)] = summary


class _Profile:
    def __init__(self, existing: ProfileDocument | None = None) -> None:
        self.profile = existing

    async def get(self, *, user_id):
        if self.profile is not None and self.profile.user_id != user_id:
            return None
        return self.profile

    async def upsert(self, profile) -> None:
        self.profile = profile


class _Episodic:
    def __init__(self) -> None:
        self.events: list[EpisodicEvent] = []

    async def add(self, event) -> None:
        existing = {item.event_id for item in self.events}
        if event.event_id not in existing:
            self.events.append(event)

    async def query(self, plan, query):
        return tuple(self.events)


def _stores():
    working = _Working()
    summary = _Summary()
    profile = _Profile()
    episodic = _Episodic()
    return MemoryStores(
        working=working,
        summary=summary,
        profile=profile,
        episodic=episodic,
    ), working, summary, profile, episodic


def test_writer_persists_working_compacts_and_records_durable_candidates() -> None:
    async def scenario() -> None:
        stores, working, summary, profile, episodic = _stores()
        writer = DefaultMemoryWriter(
            stores,
            config=MemoryConfig(
                working_max_items=10,
                working_compaction_threshold=2,
                working_keep_after_compaction=1,
                summary_max_chars=120,
            ),
        )
        request = MemoryWriteRequest(
            user_id="user-1",
            session_id="session-1",
            turns=(
                WorkingTurn(
                    role="user",
                    content="以后不考虑顶楼，拒绝房源 A",
                    source_event_id="event-user",
                ),
                WorkingTurn(role="assistant", content="好的", source_event_id="event-assistant"),
            ),
            source_event_ids=("event-user", "event-assistant"),
            allow_durable_extraction=True,
            covered_event_seq=9,
        )

        result = await writer.write(request)

        assert result.overall_status.value == "ok"
        assert result.written_counts["working"] == 2
        assert result.written_counts["summary"] == 1
        assert result.written_counts["profile"] == 1
        assert result.written_counts["episodic"] == 1
        assert summary.items[("user-1", "session-1")].covered_event_seq == 9
        assert len(working.items[("user-1", "session-1")]) == 1
        assert profile.profile is not None
        assert profile.profile.preferences == ("avoid:顶楼",)
        assert len(episodic.events) == 1
        assert result.details["episodic"]["event_ids"]

    asyncio.run(scenario())


def test_writer_skips_durable_layers_for_non_completed_run() -> None:
    async def scenario() -> None:
        stores, _, _, profile, episodic = _stores()
        writer = DefaultMemoryWriter(stores)
        result = await writer.write(
            MemoryWriteRequest(
                user_id="user-1",
                session_id="session-1",
                turns=(WorkingTurn(role="user", content="以后偏好地铁附近"),),
                run_status="terminated",
                allow_durable_extraction=False,
            )
        )
        assert result.layer_status["profile"].value == "skipped"
        assert result.layer_status["episodic"].value == "skipped"
        assert profile.profile is None
        assert episodic.events == []

    asyncio.run(scenario())


class _FailingCompactor:
    async def compact(self, **kwargs):
        raise RuntimeError("summary model failed")


def test_summary_failure_keeps_working_memory_and_reports_partial_status() -> None:
    async def scenario() -> None:
        stores, working, summary, _, _ = _stores()
        writer = DefaultMemoryWriter(
            stores,
            config=MemoryConfig(
                working_max_items=10,
                working_compaction_threshold=2,
                working_keep_after_compaction=1,
            ),
            compactor=_FailingCompactor(),
        )
        result = await writer.write(
            MemoryWriteRequest(
                user_id="user-1",
                session_id="session-1",
                turns=(
                    WorkingTurn(role="user", content="one"),
                    WorkingTurn(role="assistant", content="two"),
                ),
            )
        )
        assert result.overall_status.value == "partial"
        assert result.layer_status["summary"].value == "unavailable"
        assert summary.items == {}
        assert len(working.items[("user-1", "session-1")]) == 2

    asyncio.run(scenario())


def test_candidate_extractor_does_not_persist_obvious_personal_identifiers() -> None:
    async def scenario() -> None:
        stores, _, _, profile, episodic = _stores()
        writer = DefaultMemoryWriter(stores)
        result = await writer.write(
            MemoryWriteRequest(
                user_id="user-1",
                session_id="session-1",
                turns=(
                    WorkingTurn(
                        role="user",
                        content="以后联系我 13812345678，不考虑顶楼",
                    ),
                ),
                allow_durable_extraction=True,
            )
        )
        assert result.written_counts["profile"] == 0
        assert result.written_counts["episodic"] == 0
        assert profile.profile is None
        assert episodic.events == []

    asyncio.run(scenario())


def test_profile_correction_removes_only_an_exact_existing_preference() -> None:
    async def scenario() -> None:
        stores, _, _, profile, _ = _stores()
        profile.profile = ProfileDocument(
            user_id="user-1",
            preferences=("avoid:顶楼", "prefer:近地铁"),
            version=2,
        )
        writer = DefaultMemoryWriter(stores)
        result = await writer.write(
            MemoryWriteRequest(
                user_id="user-1",
                session_id="session-2",
                turns=(WorkingTurn(role="user", content="以后不再考虑顶楼"),),
                allow_durable_extraction=True,
            )
        )
        assert result.written_counts["profile"] == 1
        assert profile.profile is not None
        assert profile.profile.preferences == ("prefer:近地铁",)
        assert profile.profile.version == 3

    asyncio.run(scenario())


def test_candidate_extractor_blocks_bank_and_secret_like_identifiers() -> None:
    async def scenario() -> None:
        for text in ("以后喜欢朝南，银行卡: 6222021234567890123", "以后喜欢朝南，密码: secret-value"):
            stores, _, _, profile, episodic = _stores()
            writer = DefaultMemoryWriter(stores)
            result = await writer.write(
                MemoryWriteRequest(
                    user_id="user-1",
                    session_id="session-sensitive",
                    turns=(WorkingTurn(role="user", content=text),),
                    allow_durable_extraction=True,
                )
            )
            assert result.written_counts["profile"] == 0
            assert result.written_counts["episodic"] == 0
            assert profile.profile is None
            assert episodic.events == []

    asyncio.run(scenario())

