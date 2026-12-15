from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

import pytest

from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.messages import Message, ToolCall
from rentalmind.runtime.errors import RunResumeError
from rentalmind.runtime.events import EventLog, EventType
from rentalmind.runtime.loop import Runtime
from rentalmind.runtime.persistence.in_memory import (
    InMemoryActiveRunStore,
    InMemoryIdempotencyStore,
    InMemoryRunLock,
    InMemorySnapshotStore,
)
from rentalmind.runtime.persistence.models import SessionSnapshot
from rentalmind.runtime.state import RunStatus
from rentalmind.capabilities.registry import CapabilityRegistry


def _runtime(*, llm, events, snapshots, active):
    return Runtime(
        llm=llm,
        registry=CapabilityRegistry(),
        event_log=events,
        snapshot_store=snapshots,
        active_run_store=active,
    )


def _claim(store, key, ttl=240):
    return store.claim(key, payload_hash="hash", pending_ttl=ttl)


def _assert_atomic_claim(store):
    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(lambda _: _claim(store, "same-request"), range(8)))
    owners = [owner for owner, _ in results if owner is not None]
    assert len(owners) == 1
    assert sum(item is not None and item["__status"] == "pending" for _, item in results) == 7

    response = {"run_id": "run-1", "status": "completed"}
    store.put("same-request", response, owner=owners[0], payload_hash="hash")
    assert _claim(store, "same-request") == (None, {**response, "__payload_hash": "hash"})
    store.put("same-request", {"run_id": "run-2"}, owner=owners[0], payload_hash="hash")
    assert store.get("same-request") == {**response, "__payload_hash": "hash"}


def test_idempotency_store_claim_is_atomic_under_concurrent_first_requests(monkeypatch) -> None:
    from rentalmind.runtime.persistence import in_memory
    store = InMemoryIdempotencyStore()
    _assert_atomic_claim(store)
    monkeypatch.setattr(in_memory, "monotonic", lambda: 0)
    old, _ = _claim(store, "new", ttl=1)
    monkeypatch.setattr(in_memory, "monotonic", lambda: 1)
    current, _ = _claim(store, "new")
    store.release("new", owner=old)
    assert store.get("new")["__owner"] == current
    store.release("new", owner=current)
    assert store.get("new") is None


def test_redis_idempotency_claim_uses_one_atomic_first_writer() -> None:
    pytest.importorskip("redis")
    from rentalmind.runtime.persistence.redis_store import RedisIdempotencyStore

    class FakeRedis:
        def __init__(self) -> None:
            self.values: dict[str, str] = {}
            self._lock = Lock()

        def set(self, key, value, *, ex, nx=False):
            del ex
            with self._lock:
                if nx and key in self.values:
                    return False
                self.values[key] = value
                return True

        def get(self, key):
            with self._lock:
                return self.values.get(key)

        def eval(self, script, numkeys, key, owner, value, ttl):
            del script, numkeys, ttl
            with self._lock:
                current = self.values.get(key)
                if current is None:
                    return 0
                decoded = __import__("json").loads(current)
                if (
                    decoded.get("__status") != "pending"
                    or decoded.get("__owner") != owner
                ):
                    return 0
                if value:
                    self.values[key] = value
                else:
                    del self.values[key]
                return 1

    store = RedisIdempotencyStore(FakeRedis(), retention_seconds=30)
    _assert_atomic_claim(store)
    old, _ = _claim(store, "stale-request")
    del store.client.values[store._key("stale-request")]
    new_store = RedisIdempotencyStore(store.client, retention_seconds=30)
    current, _ = _claim(new_store, "stale-request")
    store.release("stale-request", owner=old)
    store.put("stale-request", {"run_id": "old"}, owner=old, payload_hash="hash")
    assert new_store.get("stale-request")["__owner"] == current
    new_store.release("stale-request", owner=current)
    assert new_store.get("stale-request") is None


def test_run_lock_renews_only_while_owned() -> None:
    lock = InMemoryRunLock()
    assert lock.renew("run-1") is False
    assert lock.acquire("run-1") is True
    assert lock.renew("run-1") is True
    lock.release("run-1")
    assert lock.renew("run-1") is False


def test_waiting_run_can_resume_after_runtime_reconstruction() -> None:
    events = EventLog()
    snapshots = InMemorySnapshotStore()
    active = InMemoryActiveRunStore()
    first_runtime = _runtime(
        llm=ScriptedFakeLLM(responses=[Message.assistant(tool_calls=(ToolCall("ask-1", "ask_user", {"question": "请补充合同"}),))]),
        events=events,
        snapshots=snapshots,
        active=active,
    )

    first = asyncio.run(
        first_runtime.run(
            user_message="审查合同",
            user_id="user-1",
            session_id="session-1",
        )
    )
    assert first.status == RunStatus.WAITING_USER
    assert active.get_active_run(user_id="user-1", session_id="session-1") == first.run_id

    restarted_runtime = _runtime(
        llm=ScriptedFakeLLM(responses=[Message.assistant("审查完成")]),
        events=events,
        snapshots=snapshots,
        active=active,
    )
    resumed = asyncio.run(
        restarted_runtime.resume(
            run_id=first.run_id,
            user_message="合同文本",
            user_id="user-1",
            session_id="session-1",
        )
    )

    assert resumed.run_id == first.run_id
    assert resumed.status == RunStatus.COMPLETED
    assert active.get_active_run(user_id="user-1", session_id="session-1") is None
    assert [event.type for event in events.for_run(first.run_id)][-3:] == [
        EventType.MODEL_CALL_COMPLETED,
        EventType.ASSISTANT_RESPONSE_RECORDED,
        EventType.RUN_COMPLETED,
    ]


def test_startup_rebuilds_waiting_run_active_index() -> None:
    events = EventLog()
    snapshots = InMemorySnapshotStore()
    active = InMemoryActiveRunStore()
    runtime = _runtime(
        llm=ScriptedFakeLLM(responses=[Message.assistant(tool_calls=(ToolCall("ask-1", "ask_user", {"question": "补充"}),))]),
        events=events,
        snapshots=snapshots,
        active=active,
    )
    result = asyncio.run(
        runtime.run(user_message="需要补充", user_id="user-1", session_id="session-1")
    )
    assert result.status == RunStatus.WAITING_USER
    active.clear_active_run(user_id="user-1", session_id="session-1", run_id=result.run_id)
    assert active.get_active_run(user_id="user-1", session_id="session-1") is None

    restarted = _runtime(
        llm=ScriptedFakeLLM(responses=[Message.assistant("完成")]),
        events=events,
        snapshots=snapshots,
        active=active,
    )
    assert restarted.recover_orphaned_runs() == 0
    assert active.get_active_run(user_id="user-1", session_id="session-1") == result.run_id


def test_resume_rejects_wrong_owner_and_terminal_run() -> None:
    events = EventLog()
    snapshots = InMemorySnapshotStore()
    active = InMemoryActiveRunStore()
    runtime = _runtime(
        llm=ScriptedFakeLLM(responses=[Message.assistant(tool_calls=(ToolCall("ask-1", "ask_user", {"question": "补充信息"}),))]),
        events=events,
        snapshots=snapshots,
        active=active,
    )
    result = asyncio.run(
        runtime.run(user_message="需要补充", user_id="user-1", session_id="session-1")
    )

    with pytest.raises(RunResumeError, match="ownership"):
        asyncio.run(
            runtime.resume(
                run_id=result.run_id,
                user_message="恶意补充",
                user_id="user-2",
                session_id="session-1",
            )
        )

    terminal_runtime = _runtime(
        llm=ScriptedFakeLLM(responses=[Message.assistant("完成")]),
        events=events,
        snapshots=snapshots,
        active=active,
    )
    completed = asyncio.run(
        terminal_runtime.resume(
            run_id=result.run_id,
            user_message="正确补充",
            user_id="user-1",
            session_id="session-1",
        )
    )
    assert completed.status == RunStatus.COMPLETED
    with pytest.raises(RunResumeError, match="not resumable"):
        asyncio.run(
            terminal_runtime.resume(
                run_id=result.run_id,
                user_message="再次补充",
                user_id="user-1",
                session_id="session-1",
            )
        )


def test_invalid_snapshot_falls_back_to_event_replay() -> None:
    events = EventLog()
    snapshots = InMemorySnapshotStore()
    active = InMemoryActiveRunStore()
    runtime = _runtime(
        llm=ScriptedFakeLLM(responses=[Message.assistant(tool_calls=(ToolCall("ask-1", "ask_user", {"question": "补充"}),))]),
        events=events,
        snapshots=snapshots,
        active=active,
    )
    result = asyncio.run(
        runtime.run(user_message="需要补充", user_id="user-1", session_id="session-1")
    )
    snapshot = snapshots.load(result.run_id)
    assert snapshot is not None
    snapshots.save(
        SessionSnapshot(
            schema_version=snapshot.schema_version,
            run_id=snapshot.run_id,
            session_id=snapshot.session_id,
            user_id=snapshot.user_id,
            state=snapshot.state,
            last_event_seq=snapshot.last_event_seq,
            state_hash="corrupted",
            updated_at=snapshot.updated_at,
        )
    )
    restored = runtime.inspect(run_id=result.run_id)
    assert restored.status == RunStatus.WAITING_USER
    assert restored.last_event_seq == result.last_event_seq


def test_startup_recovery_terminates_orphaned_running_runs() -> None:
    events = EventLog()
    snapshots = InMemorySnapshotStore()
    active = InMemoryActiveRunStore()
    runtime = _runtime(
        llm=ScriptedFakeLLM(responses=[Message.assistant("done")]),
        events=events,
        snapshots=snapshots,
        active=active,
    )
    # Build a Run whose model call has not yet been driven to a terminal state.
    from rentalmind.runtime.state import RunState

    state = RunState.create(
        user_message="orphaned",
        user_id="user-1",
        session_id="session-1",
    )
    state = runtime._emit(  # noqa: SLF001 - exercise the recovery boundary
        state,
        EventType.RUN_CREATED,
        {
            "run_id": state.run_id,
            "original_user_message": state.original_user_message,
            "user_id": state.user_id,
            "limits": {
                "max_iterations": state.limits.max_iterations,
                "max_tool_calls": state.limits.max_tool_calls,
                "max_failed_tool_calls": state.limits.max_failed_tool_calls,
                "max_retries_per_tool": state.limits.max_retries_per_tool,
                "run_timeout_seconds": state.limits.run_timeout_seconds,
                "default_tool_timeout_seconds": state.limits.default_tool_timeout_seconds,
            },
        },
    )
    state = runtime._emit(state, EventType.RUN_STARTED, {})  # noqa: SLF001
    assert state.status == RunStatus.RUNNING

    assert runtime.recover_orphaned_runs() == 1
    assert runtime.inspect(run_id=state.run_id).status == RunStatus.TERMINATED
