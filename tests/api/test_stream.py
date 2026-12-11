import asyncio
import json

from fastapi.testclient import TestClient

from rentalmind.api.main import create_app
from rentalmind.api.stream import chat_events
from rentalmind.app import build_application
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.events import EventType as E
from rentalmind.runtime.messages import Message, ToolCall


def parse(text):
    frames = []
    for chunk in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in chunk.splitlines() if ": " in line)
        if "data" in fields:
            frames.append((fields.get("id"), fields["event"], json.loads(fields["data"])))
    return frames


def test_stream_uses_same_run_to_wait_and_resume():
    llm = ScriptedFakeLLM([
        Message.assistant(tool_calls=(ToolCall("plan", "update_plan", {"steps": []}),)),
        Message.assistant(tool_calls=(ToolCall("ask", "ask_user", {"question": "Continue?"}),)),
        Message.assistant("done"),
    ])
    app = create_app(assembly_factory=lambda *_: build_application(llm=llm, memory_mode="none"))
    with TestClient(app) as client:
        first = client.post("/v1/chat/stream", json={"message": "start", "session_id": "s"})
        assert first.headers["content-type"].startswith("text/event-stream")
        events = parse(first.text)
        assert [name for _, name, _ in events if name in {"run_created", "plan_updated", "run_waiting_user"}] == [
            "run_created", "plan_updated", "run_waiting_user"]
        run_id = events[-1][2]["run_id"]
        second = client.post("/v1/chat/stream", json={"message": "yes", "session_id": "s", "run_id": run_id})
        resumed = parse(second.text)
        assert resumed[-1][2]["answer"] == "done" and resumed[-1][2]["run_id"] == run_id
        assert int(resumed[0][0]) > max(int(seq) for seq, _, _ in events if seq)


def test_stream_heartbeat_and_disconnect_closes_active_tool():
    async def run():
        entered = asyncio.Event()
        app = build_application(llm=ScriptedFakeLLM([
            Message.assistant(tool_calls=(ToolCall("search", "search_listings", {"city": "上海"}),)),
        ]), memory_mode="none")
        original = app.runtime.tool_executor.execute_prepared
        async def parked(prepared, **kwargs):
            if prepared.spec.name == "search_listings":
                entered.set()
                await asyncio.Future()
            return await original(prepared, **kwargs)
        app.runtime.tool_executor.execute_prepared = parked
        runtime = app.runtime
        stream = chat_events(runtime, "cancel", 0, runtime.run(run_id="cancel", user_message="search"), heartbeat=.01)
        while not entered.is_set():
            await anext(stream)
        ping = False
        for _ in range(10):
            if (await anext(stream)).startswith(": ping"):
                ping = True
                break
        assert ping
        await stream.aclose()
        events = runtime.event_log.for_run("cancel")
        assert sum(event.type == E.TOOL_RESULT_RECORDED for event in events) == 1
        assert runtime.inspect(run_id="cancel").status == "terminated"
    asyncio.run(run())


def test_stream_fills_lossy_subscription_from_event_log():
    async def run():
        app = build_application(llm=ScriptedFakeLLM([Message.assistant("done")]), memory_mode="none")
        runtime = app.runtime
        original = runtime.subscribe

        async def lossy(run_id):
            async for event in original(run_id):
                if event.type == E.RUN_COMPLETED:
                    yield event

        runtime.subscribe = lossy
        async def operation():
            from rentalmind.api.main import _to_chat_response
            result = await runtime.run(run_id="gap", user_message="hello")
            return _to_chat_response(result, session_id="default")
        data = "".join([line async for line in chat_events(runtime, "gap", 0, operation())])
        assert [name for _, name, _ in parse(data)] == [
            "run_created", "model_turn_started", "run_completed", "chat_result"]
    asyncio.run(run())
