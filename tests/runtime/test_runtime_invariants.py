"""Seeded Runtime invariants across independent failure and timing schedules."""

import asyncio
import json
import random
from dataclasses import asdict, replace

import pytest

from rentalmind.app import build_application
from rentalmind.capabilities.registry import CapabilityRegistry
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.llm.protocol import ModelResponse
from rentalmind.memory.backends.in_memory import local_stores
from rentalmind.memory.config import MemoryConfig
from rentalmind.memory.embeddings import HashEmbeddingProvider
from rentalmind.runtime.events import EventType as E
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.events import EventType
from rentalmind.runtime.messages import Message, ToolCall
from rentalmind.runtime.persistence.codec import canonical_state_hash, snapshot_for_state
from rentalmind.runtime.persistence.in_memory import InMemorySnapshotStore
from rentalmind.runtime.state import RunLimits, RunState
from rentalmind.tools.spec import ToolSpec


def tool_call(name, id_, **args):
    return Message.assistant(tool_calls=(ToolCall(id_, name, args),))


def register(handler):
    registry = CapabilityRegistry()
    registry.register(ToolSpec(name="lookup", description="Look up a value", handler=handler,
                               input_schema={"type": "object"}))
    return registry


@pytest.mark.parametrize("seed", range(8))
def test_snapshot_cut_and_corruption(seed):
    async def run():
        rng = random.Random(seed)
        replies = [tool_call("lookup", str(i), value=rng.randrange(1000)) for i in range(rng.randint(1, 5))]
        runtime = Runtime(llm=ScriptedFakeLLM([*replies, Message.assistant("done")]),
                          registry=register(lambda args, _: args))
        result = await runtime.run(user_message="hello")
        events = runtime.event_log.for_run(result.run_id)
        full = runtime.recovery.restore(result.run_id)
        cut = rng.randrange(1, len(events))
        first = events[0]
        state = RunState(first.run_id, first.session_id, first.payload["original_user_message"])
        for event in events[:cut]:
            state = runtime.reducer.apply(state, event)
        snapshot = snapshot_for_state(state)
        store = InMemorySnapshotStore()
        runtime.recovery.snapshot_store = store
        for candidate in (snapshot, replace(snapshot, state_hash="corrupt"),
                          replace(snapshot, last_event_seq=10000),
                          replace(snapshot, state={**snapshot.state, "run_id": "wrong"})):
            store._snapshots[result.run_id] = candidate
            restored = runtime.recovery.restore(result.run_id)
            assert restored == full
            assert canonical_state_hash(restored) == canonical_state_hash(full)

    asyncio.run(run())


@pytest.mark.parametrize("seed", range(8))
def test_cancellation_boundaries_close_tool_results(seed):
    async def run():
        boundary = ["memory", "model", "single", "batch"][random.Random(seed).randrange(4)]
        entered = asyncio.Event()

        async def pause():
            entered.set()
            await asyncio.Future()

        class Memory:
            async def read(self, _):
                return await pause()

        async def handler(args, _):
            return await pause() if args["value"] else {"ok": True}

        class LLM:
            async def respond(self, **kwargs):
                if boundary == "model":
                    await pause()
                batch = boundary == "batch"
                calls = (ToolCall("first", "lookup", {"value": not batch}),)
                if batch:
                    calls += (ToolCall("second", "lookup", {"value": True}),)
                return ModelResponse(Message.assistant(tool_calls=calls))

        runtime = Runtime(llm=LLM(), registry=register(handler), memory_reader=Memory() if boundary == "memory" else None)
        task = asyncio.create_task(runtime.run(user_message="test"))
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        result = await asyncio.wait_for(task, 2)
        events = runtime.event_log.for_run(result.run_id)
        requested = [e.payload["tool_call_id"] for e in events if e.type == E.TOOL_CALL_REQUESTED]
        closed = [e.payload["message"]["tool_call_id"] for e in events if e.type == E.TOOL_RESULT_RECORDED]
        assert result.status == "terminated"
        assert all(closed.count(call) == 1 for call in requested)
        assert not runtime.recovery.restore(result.run_id).active_tool_call_ids

    asyncio.run(run())


@pytest.mark.parametrize("seed", range(6))
def test_budget_and_duplicate_after_resume(seed):
    async def run():
        rng = random.Random(seed)

        async def lookup(args, _):
            if args.get("error"):
                raise RuntimeError("fixture")
            if args.get("slow"):
                await asyncio.sleep(.25)
            return {"ok": True}

        replies = [tool_call("ask_user", "wait", question="Continue?"),
                   tool_call("lookup", "one", key=1),
                   tool_call("update_plan", "plan", steps=[]),
                   tool_call("lookup", "duplicate", key=1)]
        replies.extend(tool_call("lookup", f"e{i}", **{rng.choice(["slow", "error"]): True, "i": i})
                       for i in range(4))
        runtime = Runtime(llm=ScriptedFakeLLM(replies), registry=register(lookup))
        limits = RunLimits(max_iterations=7, max_tool_calls=5, max_failed_tool_calls=2,
                           default_tool_timeout_seconds=.04)
        paused = await runtime.run(user_message="start", limits=limits)
        done = await runtime.resume(run_id=paused.run_id, user_message="yes", session_id="default", user_id="anonymous")
        for attr, maximum in (("iterations", 7), ("tool_calls", 5), ("failed_tool_calls", 2)):
            assert getattr(paused, attr) <= getattr(done, attr) <= maximum
        events = runtime.event_log.for_run(paused.run_id)
        assert any(e.payload.get("error_code") == "duplicate_tool_call" for e in events)
    asyncio.run(run())


@pytest.mark.parametrize("seed", range(6))
def test_memory_faults_and_public_evidence_degrade(seed):
    async def run():
        rng = random.Random(seed)
        config = MemoryConfig(read_timeout_seconds=.01, write_timeout_seconds=.01)
        stores = local_stores(config, HashEmbeddingProvider())
        modes = rng.sample(["timeout", "error", "ok", "timeout"], 4)

        def fault(method, mode):
            async def invoke(*args, **kwargs):
                if mode == "timeout":
                    await asyncio.sleep(1)
                if mode == "error":
                    raise ConnectionError("fixture")
                return await method(*args, **kwargs)
            return invoke

        for store, name, mode in zip((stores.working, stores.summary, stores.profile, stores.episodic),
                                     ("append", "get", "get", "add"), modes):
            setattr(store, name, fault(getattr(store, name), mode))

        class Provider:
            async def search(self, *args, **kwargs):
                raise ConnectionError("fixture")

        llm = ScriptedFakeLLM([
            tool_call("search_public_evidence", "evidence", query="fixture"), Message.assistant("Done"),
            Message.assistant('{"episodic_candidates":[{"event_type":"decision","summary":"Test","confidence":1}]}'),
        ])
        app = build_application(llm=llm, memory_stores=stores, public_evidence_provider=Provider(),
                                environment={"MEMORY_READ_TIMEOUT_SECONDS": ".01", "MEMORY_WRITE_TIMEOUT_SECONDS": ".01"})
        result = await app.runtime.run(user_id="u", user_message="test")
        events = app.runtime.event_log.for_run(result.run_id)
        assert result.status == "completed"
        assert any(e.type == E.MEMORY_WRITE_FAILED for e in events)
        assert any(e.type == E.TOOL_RESULT_RECORDED and e.payload["message"]["content"]["output"]["status"]
                   == "provider_unavailable" for e in events)
    asyncio.run(run())


@pytest.mark.parametrize("sample", ["13812345678", "110101199001011234", "622202123456789012",
                                    "user@example.com", "密码: sample", "Token: sample", "详细地址: 某路42号"])
def test_pii_never_reaches_durable_memory_and_image_bytes_never_reach_snapshot(sample):
    async def run():
        stores = local_stores(MemoryConfig(), HashEmbeddingProvider())
        class LLM:
            async def respond(self, *, messages, purpose, **kwargs):
                if purpose == "memory_extract":
                    assert sample not in str(messages[-1].content)
                    rows = [{"event_type": "decision", "summary": sample, "confidence": 1}]
                    return ModelResponse(Message.assistant(json.dumps({"episodic_candidates": rows}, ensure_ascii=False)))
                return ModelResponse(Message.assistant(sample))
        app = build_application(llm=LLM(), memory_stores=stores)
        image = {"type": "image", "source": {"type": "base64", "data": "raw-image-marker", "media_type": "image/png"}}
        result = await app.runtime.run(user_message=[{"type": "text", "text": sample}, image], user_id="u")
        assert result.status == "completed"
        assert sample not in result.final_message
        recorded = [event.payload["message"]["content"] for event in app.runtime.event_log.for_run(result.run_id)
                    if event.type == EventType.ASSISTANT_RESPONSE_RECORDED]
        assert recorded[-1] == result.final_message
        assert not stores.episodic.rows and await stores.profile.get(user_id="u") is None
        assert "raw-image-marker" not in str([e.to_dict() for e in app.runtime.event_log.for_run(result.run_id)])
        assert "raw-image-marker" not in str(asdict(app.runtime.snapshot_store.load(result.run_id)))
    asyncio.run(run())


def test_anonymous_case_and_episodic_are_session_scoped():
    async def run():
        from rentalmind.memory.models import EpisodicEvent, ProfileDocument, ProfileItem
        from rentalmind.tools.spec import ToolExecutionContext

        stores = local_stores(MemoryConfig(), HashEmbeddingProvider())
        await stores.profile.upsert(ProfileDocument("anonymous", (ProfileItem("pref", "budget_max", 10, "money"),)))
        await stores.episodic.add(EpisodicEvent("a", "anonymous", "one", "decision", {"summary": "quiet"}))
        llm = ScriptedFakeLLM([Message.assistant("done")])
        app = build_application(llm=llm, memory_stores=stores)
        registry = app.registry
        first = ToolExecutionContext("run", "call", session_id="one")
        other = ToolExecutionContext("run", "call", session_id="two")
        created = await registry.resolve("manage_rental_case").handler({"action": "create_case", "title": "private"}, first)
        with pytest.raises(ValueError):
            await registry.resolve("manage_rental_case").handler(
                {"action": "switch_case", "case_id": created["case"]["case_id"]}, other)
        recall = registry.resolve("recall_memory").handler
        assert (await recall({"query": "quiet", "scope": "user"}, first))["events"]
        assert not (await recall({"query": "quiet", "scope": "user"}, other))["events"]
        result = await app.runtime.run(user_message="other", session_id="two")
        assert result.status == "completed" and len(llm.calls) == 1
        assert all("budget_max" not in str(m.content) for m in llm.calls[0].messages)
    asyncio.run(run())


def test_search_display_refs_and_dynamic_plan_preserve_success_fingerprint():
    async def run():
        args = {"city": "上海", "limit": 1}
        llm = ScriptedFakeLLM([
            tool_call("search_listings", "first", **args),
            tool_call("update_plan", "plan", steps=[]),
            tool_call("search_listings", "again", **args),
            Message.assistant("done"),
        ])
        app = build_application(llm=llm, memory_mode="none", environment={"RENTALMIND_LISTINGS_PATH": ""})
        result = await app.runtime.run(user_message="search")
        events = app.runtime.event_log.for_run(result.run_id)
        assert result.status == "completed"
        assert result.tool_calls == 2
        assert any(e.payload.get("tool_call_id") == "again" and e.payload.get("error_code") == "duplicate_tool_call"
                   for e in events)

    asyncio.run(run())


def test_final_redaction_preserves_ordinary_listing_numbers_and_dates():
    from rentalmind.llm.fake import ScriptedFakeLLM

    safe = "Listing RM-622202123456789012 or #1, rent 5200.50, move in 2026-12-01."
    app = build_application(llm=ScriptedFakeLLM([Message.assistant(safe + " Call 13812345678.")]),
                            memory_mode="none")
    result = asyncio.run(app.runtime.run(user_message="Share listing details"))
    assert result.final_message == safe + " Call [REDACTED]."
