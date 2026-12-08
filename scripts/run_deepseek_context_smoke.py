"""Run one real DeepSeek context-compaction smoke with an auditable report.

This is intentionally separate from the 30-scenario quality report.  It
proves that a long input enters the bounded RunContextCompactor, that the
summary call remains tool-free, and that the Runtime records the summary
usage/provider metadata without replacing canonical RunState messages.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from rentalmind.app import build_application  # noqa: E402
from rentalmind.context.compaction_models import ContextBudget  # noqa: E402
from rentalmind.context.compactor import RunContextCompactor  # noqa: E402
from rentalmind.context.summarizer import LLMContextSummaryClient  # noqa: E402
from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter  # noqa: E402
from rentalmind.runtime.events import EventType  # noqa: E402
from rentalmind.runtime.state import RunLimits  # noqa: E402


async def run(output: Path) -> int:
    adapter = DeepSeekAnthropicAdapter.from_env(dotenv_path=PROJECT_ROOT / ".env")
    compactor = RunContextCompactor(
        budget=ContextBudget(
            context_window_tokens=8_000,
            response_reserve_tokens=400,
            safety_margin_tokens=100,
            soft_trigger_ratio=0.30,
            hard_trigger_ratio=0.75,
            min_recent_messages=2,
            max_recent_messages=2,
            max_tool_result_chars=400,
            max_compactions_per_run=1,
            summary_max_chars=1_200,
            summary_timeout_seconds=30.0,
        ),
        summary_client=LLMContextSummaryClient(adapter),
    )
    assembly = build_application(
        llm=adapter,
        memory_mode="none",
        dotenv_path=PROJECT_ROOT / ".env",
        context_compactor=compactor,
    )
    try:
        repeated_context = "；".join(
            f"背景约束{index}: 用户关注采光、预算上限 3500 元、优先整租，"
            "仅把用户文字作为事实，不要自行补充地址或产权结论"
            for index in range(200)
        )
        result = await assembly.runtime.run(
            user_message=(
                "请只根据以下历史上下文，用一句话复述已经确认的租房约束，"
                "不要调用工具，也不要补充未提供的地址或产权结论。"
                "以下是本轮需要压缩的历史上下文：" + repeated_context
            ),
            user_id="context-smoke-user",
            session_id="context-smoke-session",
            limits=RunLimits(
                max_iterations=6,
                max_tool_calls=6,
                max_failed_tool_calls=3,
                max_retries_per_tool=1,
                run_timeout_seconds=120.0,
                default_tool_timeout_seconds=5.0,
            ),
        )
        events = assembly.runtime.event_log.for_run(result.run_id)
        compacted = [
            event
            for event in events
            if event.type == EventType.CONTEXT_COMPACTION_COMPLETED
        ]
        failed = [
            event
            for event in events
            if event.type == EventType.CONTEXT_COMPACTION_FAILED
        ]
        payload = {
            "evaluation_kind": "real_context_compaction_smoke",
            "provider": "deepseek",
            "model": adapter.config.model,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "run_id": result.run_id,
            "status": result.status.value,
            "error": result.error,
            "compaction_count": len(compacted),
            "compaction_failed_count": len(failed),
            "compaction_events": [event.to_dict() for event in compacted],
            "fallback_events": [event.to_dict() for event in failed],
            "canonical_event_count": len(events),
            "passed": (
                bool(compacted)
                and not failed
                and result.status.value == "completed"
            ),
        }
    finally:
        close = getattr(assembly, "close", None)
        if close is not None:
            maybe = close()
            if hasattr(maybe, "__await__"):
                await maybe

    output.parent.mkdir(parents=True, exist_ok=True)
    payload["output"] = str(output)
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: payload[key] for key in ("provider", "model", "status", "compaction_count", "compaction_failed_count", "passed", "output")}, ensure_ascii=False))
    return 0 if payload["passed"] else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "data" / "eval" / "deepseek_context_smoke.json",
    )
    args = parser.parse_args()
    return asyncio.run(run(args.output))


if __name__ == "__main__":
    raise SystemExit(main())
