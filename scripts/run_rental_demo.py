"""Run the first RentalMind domain slice through the unified Runtime."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from rentalmind.app import build_application  # noqa: E402
from rentalmind.llm.fake import ScriptedFakeLLM  # noqa: E402
from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter  # noqa: E402
from rentalmind.runtime.actions import AgentAction  # noqa: E402
from rentalmind.runtime.events import EventType  # noqa: E402
from rentalmind.runtime.messages import ToolCall  # noqa: E402
from rentalmind.runtime.state import RunStatus  # noqa: E402


DEFAULT_REQUEST = "帮我找上海浦东两室一厅、预算6000以内、靠近地铁的房子"


def _fake_llm() -> ScriptedFakeLLM:
    def responder(messages, context, index):
        del context
        tool_messages = [message for message in messages if message.role == "tool"]
        if not tool_messages:
            return AgentAction.call_capability(
                ToolCall(
                    id="rental-demo-search-1",
                    name="search_rental_listings",
                    arguments={
                        "city": "上海",
                        "district": "浦东",
                        "max_rent": 6000,
                        "bedrooms": 2,
                        "near_metro": "地铁",
                        "tags": ["近地铁"],
                        "limit": 5,
                    },
                )
            )
        result = tool_messages[-1].content
        output = result.get("output", {}) if isinstance(result, dict) else {}
        listings = output.get("listings", []) if isinstance(output, dict) else []
        if not listings:
            return AgentAction.final_answer("没有找到符合条件的房源。")
        first = listings[0]
        return AgentAction.final_answer(
            f"找到 {output['total_matches']} 套符合条件的房源，"
            f"推荐：{first['title']}，月租 {first['monthly_rent']} 元。"
        )

    return ScriptedFakeLLM(responder=responder)


async def run(args: argparse.Namespace) -> int:
    if args.mode == "fake":
        llm = _fake_llm()
    else:
        llm = DeepSeekAnthropicAdapter.from_env(dotenv_path=PROJECT_ROOT / ".env")

    assembly = build_application(
        llm=llm,
        memory_mode=args.memory,
        dotenv_path=PROJECT_ROOT / ".env",
    )
    try:
        result = await assembly.runtime.run(
            user_message=args.request,
            session_id=args.session_id,
            user_id=args.user_id,
        )
        print(f"status={result.status.value}")
        print(f"final={result.final_message or ''}")
        print(
            "usage="
            f"iterations:{result.iterations},"
            f"tool_calls:{result.tool_calls},"
            f"failures:{result.failed_tool_calls}"
        )
        if args.show_events:
            for event in assembly.runtime.event_log.for_run(result.run_id):
                print(f"event[{event.seq}]={event.type}")
        return 0 if result.status is RunStatus.COMPLETED else 1
    finally:
        await assembly.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("fake", "deepseek"), default="fake")
    parser.add_argument("--memory", choices=("none", "remote"), default="none")
    parser.add_argument("--request", default=DEFAULT_REQUEST)
    parser.add_argument("--user-id", default="phase6-demo-user")
    parser.add_argument("--session-id", default="phase6-demo-session")
    parser.add_argument("--show-events", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(parse_args())))
