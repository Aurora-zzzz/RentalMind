import asyncio
import json

from rentalmind.app import build_application
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.memory.backends.in_memory import local_stores
from rentalmind.memory.config import MemoryConfig
from rentalmind.memory.embeddings import HashEmbeddingProvider
from rentalmind.memory.models import MemoryWriteRequest, WorkingTurn
from rentalmind.memory.writer import DefaultMemoryWriter
from rentalmind.runtime.events import EventType
from rentalmind.runtime.messages import Message

CONFIG = MemoryConfig(working_max_items=10, working_compaction_threshold=2, working_keep_after_compaction=1)
SCOPE = {"user_id": "u", "session_id": "s"}


def _stores():
    return local_stores(CONFIG, HashEmbeddingProvider())


def _request(*texts, status="completed", scope=SCOPE):
    turns = tuple(WorkingTurn("user", text, source_event_id=f"event-{i}") for i, text in enumerate(texts))
    return MemoryWriteRequest(**scope, turns=turns, source_event_ids=tuple(t.source_event_id for t in turns),
                              run_status=status, allow_durable_extraction=True, covered_event_seq=10)


def _candidate(value, operation="upsert"):
    return {"key": "floor_preference", "category": "preference", "value": value,
            "operation": operation, "confidence": .9}


def test_writer_compacts_by_coverage_and_checks_pii_before_and_after_extraction():
    async def run():
        stores = _stores()
        async def generate(messages, context, purpose):
            if purpose == "memory_summary":
                await stores.working.append(**SCOPE, turn=WorkingTurn("user", "new", source_event_id="late"))
                return Message.assistant('{"summary":"Earlier preference"}')
            assert "13800138000" not in str(messages)
            assert "[REDACTED]" in str(messages)
            return Message.assistant(json.dumps({
                "profile_candidates": [_candidate("no top floor"), _candidate("token: forged-secret")],
                "episodic_candidates": [
                    {"event_type": "listing_decision", "summary": "Noise", "confidence": .9},
                    {"event_type": "listing_decision", "summary": "a@example.com", "confidence": .9},
                ]}))
        class LLM:
            async def respond(self, *, messages, context, purpose, **_):
                from rentalmind.llm.protocol import ModelResponse
                return ModelResponse(await generate(messages, context, purpose))
        writer = DefaultMemoryWriter(stores, config=CONFIG, llm=LLM())
        result = await writer.write(_request("Older", "13800138000"))
        assert result.written_counts == {"working": 2, "summary": 1, "profile": 1, "episodic": 1}
        summary = await stores.summary.get(**SCOPE)
        assert summary.source_event_ids == ("event-0",)
        assert summary.covered_event_seq == 10
        turns = await stores.working.read_recent(**SCOPE, limit=10)
        assert [turn.source_event_id for turn in turns] == ["event-1", "late"]
        assert (await stores.profile.get(user_id="u")).items[0].value == "no top floor"
    asyncio.run(run())


def test_failed_summary_keeps_working_and_noncompleted_or_anonymous_never_extract():
    async def run():
        stores = _stores()
        llm = ScriptedFakeLLM()
        writer = DefaultMemoryWriter(stores, config=CONFIG, llm=llm)
        result = await writer.write(_request("first", "second", status="failed"))
        assert result.layer_status["summary"] == "unavailable"
        assert await stores.summary.get(**SCOPE) is None
        assert len(await stores.working.read_recent(**SCOPE, limit=10)) == 2
        await writer.write(_request("hello", scope={"user_id": "anonymous", "session_id": "s"}))
        assert [call.purpose for call in llm.calls] == ["memory_summary"]
    asyncio.run(run())


def test_profile_upsert_dedup_change_and_remove():
    async def run():
        stores = _stores()
        llm = ScriptedFakeLLM(responses=[
            Message.assistant(json.dumps({"profile_candidates": [row]}))
            for row in (_candidate("low"), _candidate("low"), _candidate("high"), _candidate(None, "remove"))
        ])
        writer = DefaultMemoryWriter(stores, config=CONFIG, llm=llm)
        for value in range(4):
            await writer.write(_request(str(value)))
        profile = await stores.profile.get(user_id="u")
        assert profile.version == 3
        old, newer = profile.items
        assert old.status == newer.status == "superseded"
        assert old.superseded_by == newer.item_id
        assert newer.superseded_by is None
    asyncio.run(run())


def test_memory_extraction_failure_is_logged_and_persisted_without_content(caplog):
    async def run():
        class BrokenExtractor:
            async def extract(self, *_args, **_kwargs):
                raise ValueError("private extraction content")

        app = build_application(
            llm=ScriptedFakeLLM(responses=[Message.assistant("done")]), memory_mode="local",
        )
        app.runtime.memory_writer.extractor = BrokenExtractor()
        result = await app.runtime.run(user_message="My preference", user_id="u")
        event = next(event for event in app.runtime.event_log.for_run(result.run_id)
                     if event.type == EventType.MEMORY_WRITE_FAILED)
        assert result.final_message == "done"
        assert event.payload["details"]["memory_extract"] == {"error_type": "ValueError"}
        assert "private extraction content" not in str(event.payload)

    asyncio.run(run())
    assert "memory_extract failed (ValueError)" in caplog.text
    assert "private extraction content" not in caplog.text
