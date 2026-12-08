"""Run the phase 4 Runtime against the configured DeepSeek API.

This is a smoke/demo entry point, not a business API. It registers one safe
echo Tool so the model can demonstrate the full model -> Tool -> model loop.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter  # noqa: E402
from rentalmind.runtime.loop import Runtime  # noqa: E402
from rentalmind.tools.registry import ToolRegistry  # noqa: E402
from rentalmind.tools.spec import ToolExecutionContext, ToolSpec  # noqa: E402
from rentalmind.understanding.service import LLMRequestUnderstanding  # noqa: E402


def echo_tool(arguments: dict[str, object], context: ToolExecutionContext) -> dict[str, object]:
    return {"echo": arguments.get("text", "")}


def build_runtime() -> Runtime:
    adapter = DeepSeekAnthropicAdapter.from_env(
        dotenv_path=PROJECT_ROOT / ".env",
    )
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="echo",
            description="Echo the supplied text. Use this only when the user asks to echo text.",
            input_schema={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
                "additionalProperties": False,
            },
            handler=echo_tool,
        )
    )
    return Runtime(
        llm=adapter,
        registry=registry,
        request_understanding=LLMRequestUnderstanding(adapter),
    )


async def main(user_message: str) -> int:
    result = await build_runtime().run(user_message=user_message)
    print(result.final_message or result.error or result.waiting_reason or result.status)
    return 0 if result.status.value == "completed" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run RentalMindAgentPy with DeepSeek")
    parser.add_argument("message", help="User message to send to DeepSeek")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(args.message)))
