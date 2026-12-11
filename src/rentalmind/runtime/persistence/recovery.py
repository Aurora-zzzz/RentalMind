"""Snapshot replay and lease ownership for run execution."""

import asyncio
import logging
from contextlib import asynccontextmanager

from ..errors import RunNotFoundError, RunResumeConflict
from ..events import EventType
from ..state import RunLimits, RunState, RunStatus
from .contracts import DurableEventLog, RunLock
from .codec import canonical_state_hash, snapshot_for_state, state_from_dict

logger = logging.getLogger(__name__)


class RunRecovery:
    def __init__(self, event_log: DurableEventLog, snapshot_store, active_run_store, run_lock: RunLock, reducer):
        self.event_log = event_log
        self.snapshot_store = snapshot_store
        self.active_run_store = active_run_store
        self.run_lock = run_lock
        self.reducer = reducer

    @asynccontextmanager
    async def lease(self, run_id):
        if not self.run_lock.acquire(run_id):
            raise RunResumeConflict(f"Run {run_id} is already owned")
        owner = asyncio.current_task()
        heartbeat = asyncio.create_task(self._heartbeat(run_id, owner))
        try:
            yield
        finally:
            heartbeat.cancel()
            try:
                await heartbeat
            except asyncio.CancelledError:
                pass
            finally:
                self.run_lock.release(run_id)

    async def _heartbeat(self, run_id, owner):
        ttl = getattr(self.run_lock, "ttl_seconds", 60)
        while True:
            await asyncio.sleep(max(0.05, min(ttl / 3, 5)))
            try:
                if self.run_lock.renew(run_id):
                    continue
            except Exception:
                logger.warning("Lease renewal failed for %s", run_id)
            owner.cancel("Run lease lost")
            return

    def restore(self, run_id):
        events = self.event_log.for_run(run_id)
        if not events:
            raise RunNotFoundError(f"Run {run_id} was not found")
        try:
            snapshot = self.snapshot_store.load(run_id)
            if snapshot is not None:
                state = state_from_dict(snapshot.state)
                if (
                    snapshot.run_id != run_id or state.run_id != run_id
                    or state.session_id != events[0].session_id
                    or state.user_id != events[0].payload.get("user_id", "anonymous")
                    or state.last_event_seq != snapshot.last_event_seq
                    or not events[0].seq <= state.last_event_seq <= events[-1].seq
                    or canonical_state_hash(state) != snapshot.state_hash
                ):
                    raise ValueError("Snapshot identity, sequence or hash mismatch")
        except Exception:
            logger.warning("Ignoring invalid snapshot for %s", run_id)
            snapshot = None
        if snapshot is None:
            first = events[0]
            if first.type != EventType.RUN_CREATED or first.seq != 1:
                raise ValueError("Run creation event is missing")
            state = RunState(
                run_id=first.run_id,
                session_id=first.session_id,
                original_user_message=first.payload.get("original_user_message", ""),
                user_id=first.payload.get("user_id", "anonymous"),
                limits=RunLimits(**first.payload.get("limits", {})),
            )
        for event in events:
            if event.seq > state.last_event_seq:
                state = self.reducer.apply(state, event)
        return state

    def persist(self, state):
        try:
            self.snapshot_store.save(snapshot_for_state(state))
        except Exception:
            logger.warning("Snapshot unavailable for %s; event replay remains available", state.run_id)
        try:
            if state.status == RunStatus.WAITING_USER:
                self.active_run_store.set_active_run(
                    user_id=state.user_id, session_id=state.session_id, run_id=state.run_id,
                )
            elif state.status in {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.TERMINATED}:
                self.active_run_store.clear_active_run(
                    user_id=state.user_id, session_id=state.session_id, run_id=state.run_id,
                )
        except Exception:
            logger.warning("Active run index unavailable for %s", state.run_id)

    def recover(self, close_calls, emit):
        recovered = 0
        for run_id in self.event_log.run_ids():
            if not self.run_lock.acquire(run_id):
                continue
            try:
                state = self.restore(run_id)
                if state.status == RunStatus.WAITING_USER:
                    self.persist(state)
                elif state.status == RunStatus.RUNNING:
                    state = close_calls(state, "process_restart_recovery")
                    emit(state, EventType.RUN_TERMINATED, {"reason": "process_restart_recovery"})
                    recovered += 1
            except Exception:
                logger.warning("Could not recover run %s", run_id, exc_info=True)
            finally:
                self.run_lock.release(run_id)
        return recovered
