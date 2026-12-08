"""Non-business tools used by phase 1 tests."""

from __future__ import annotations

import asyncio
from typing import Any

from rentalmind.tools.spec import ToolExecutionContext


class CallCounter:
    def __init__(self) -> None:
        self.count = 0


def echo_tool(
    arguments: dict[str, Any],
    context: ToolExecutionContext,
) -> dict[str, Any]:
    return {"echo": arguments["text"], "tool_call_id": context.tool_call_id}


def failing_tool(
    arguments: dict[str, Any],
    context: ToolExecutionContext,
) -> dict[str, Any]:
    raise RuntimeError("deliberate test failure")


async def slow_tool(
    arguments: dict[str, Any],
    context: ToolExecutionContext,
) -> dict[str, Any]:
    await asyncio.sleep(0.05)
    return {"slow": True}

