"""Print SSE lifecycle events and resume a paused run."""

import argparse
import json
import sys
import threading
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rentalmind.api.main import create_app
from rentalmind.app import build_application
from rentalmind.llm.fake import ScriptedFakeLLM
from rentalmind.runtime.messages import Message, ToolCall


def read_stream(base, request):
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    body = json.dumps(request).encode()
    result = None
    with urllib.request.urlopen(urllib.request.Request(base + "/v1/chat/stream", body, headers), timeout=185) as stream:
        event = None
        for raw in stream:
            line = raw.decode("utf-8").strip()
            print(line, flush=True)
            if line.startswith("event: "):
                event = line[7:]
            elif event == "chat_result" and line.startswith("data: "):
                result = json.loads(line[6:])
    return result


def fake_app():
    def call(id_, name, **args):
        return Message.assistant(tool_calls=(ToolCall(id_, name, args),))
    messages = [
        call("plan", "update_plan", steps=[{"id": "1", "title": "Compare goals", "status": "in_progress"}]),
        call("ask", "ask_user", question="Create another case or update the current one?"),
        call("search", "search_listings", city="上海", limit=1),
        Message.assistant("已根据你的选择继续，房源结果见上方。"),
    ]
    return create_app(assembly_factory=lambda *_: build_application(
        llm=ScriptedFakeLLM(messages), memory_mode="none"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("fake", "live"), default="fake")
    parser.add_argument("--url", default="http://127.0.0.1:18020")
    parser.add_argument("--message", default="请先列计划；有重要档案决策时请确认后继续。")
    parser.add_argument("--resume-message", default="保留当前档案，继续找上海房源。")
    args = parser.parse_args()
    server = thread = None
    if args.mode == "fake":
        import socket
        import time

        import uvicorn

        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        args.url = f"http://127.0.0.1:{port}"
        server = uvicorn.Server(uvicorn.Config(fake_app(), host="127.0.0.1", port=port, log_level="warning"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        if not server.started:
            raise RuntimeError("Demo server did not start")
    try:
        payload = {"message": args.message, "session_id": "stream-demo"}
        result = read_stream(args.url, payload)
        if result and result["status"] == "waiting_user":
            result = read_stream(args.url, {**payload, "run_id": result["run_id"], "message": args.resume_message})
        return int(not result or result["status"] != "completed")
    finally:
        if server:
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
