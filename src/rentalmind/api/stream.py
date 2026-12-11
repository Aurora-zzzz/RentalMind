"""Follow committed runtime events, repairing gaps from the canonical log."""

import asyncio
import json
from contextlib import suppress

import anyio
from fastapi import HTTPException

from ..runtime.events import EventType

EVENT_NAMES = {
    EventType.RUN_CREATED: "run_created",
    EventType.PLAN_UPDATED: "plan_updated",
    EventType.MODEL_TURN_STARTED: "model_turn_started",
    EventType.TOOL_CALL_REQUESTED: "tool_call_requested",
    EventType.TOOL_RESULT_RECORDED: "tool_result_recorded",
    EventType.CONTEXT_COMPACTION_COMPLETED: "context_compaction_completed",
    EventType.RUN_WAITING_FOR_USER: "run_waiting_user",
    EventType.RUN_COMPLETED: "run_completed",
    EventType.RUN_FAILED: "run_failed",
    EventType.RUN_TERMINATED: "run_terminated",
}


def frame(kind, data, seq=None):
    ident = f"id: {seq}\n" if seq is not None else ""
    return f"{ident}event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def chat_events(runtime, run_id, cursor, operation, *, heartbeat=10):
    subscription = runtime.subscribe(run_id)
    wakeup = asyncio.create_task(anext(subscription))
    work = asyncio.create_task(operation)
    try:
        while True:
            ready, _ = await asyncio.wait((wakeup, work), timeout=heartbeat,
                                          return_when=asyncio.FIRST_COMPLETED)
            # Drain from the durable log, including events published before registration.
            batch = [event for event in runtime.event_log.for_run(run_id) if event.seq > cursor]
            for event in batch:
                cursor = event.seq
                kind = EVENT_NAMES.get(event.type)
                if kind:
                    yield frame(kind, event.to_dict(), event.seq)
            if work in ready:
                try:
                    result = work.result()
                except HTTPException as exc:
                    yield frame("request_error", {"status": exc.status_code, "detail": exc.detail})
                else:
                    yield frame("chat_result", result.model_dump())
                break
            if wakeup in ready:
                wakeup.result()
                wakeup = asyncio.create_task(anext(subscription))
            elif not ready:
                yield ": ping\n\n"
    finally:
        with anyio.CancelScope(shield=True):
            wakeup.cancel()
            if not work.done():
                work.cancel()
            await asyncio.gather(wakeup, work, return_exceptions=True)
            with suppress(StopAsyncIteration):
                await subscription.aclose()
