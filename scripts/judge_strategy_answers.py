"""Run an advisory DeepSeek judge over saved strategy-evaluation answers.

This script does not rerun Runtime scenarios. It reads a prior real-model
report, sends each saved answer plus its evidence to a separate judge prompt,
and writes a new report. Engineering correctness remains deterministic.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from rentalmind.context.models import ContextSnapshot  # noqa: E402
from rentalmind.evaluation.judge import (  # noqa: E402
    JUDGE_DIMENSIONS,
    build_judge_prompt,
    parse_judge_response,
)
from rentalmind.evaluation.provenance import (  # noqa: E402
    git_provenance,
    sha256_file,
    sha256_json,
)
from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter  # noqa: E402
from rentalmind.runtime.messages import Message  # noqa: E402


DEFAULT_INPUT = PROJECT_ROOT / "data" / "eval" / "strategy" / "p0_deepseek_baseline.json"
DEFAULT_RUBRIC = PROJECT_ROOT / "data" / "eval" / "strategy" / "judge_rubric_v1.json"
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "eval" / "strategy" / "p0_deepseek_llm_judge.json"


def _load_catalog() -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for path in (
        PROJECT_ROOT / "data" / "eval" / "legacy_core_scenarios.json",
        PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json",
    ):
        if not path.exists():
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        items = payload.get("scenarios", []) if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict) and item.get("id"):
                result[str(item["id"])] = item
    return result


def _load_specs(path: Path) -> dict[str, dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {
        str(item["scenario_id"]): dict(item)
        for item in payload.get("scenarios", [])
        if isinstance(item, dict) and item.get("scenario_id")
    }


def _safe_result(row: dict[str, Any]) -> dict[str, Any]:
    quality = row.get("quality") or {}
    return {
        "scenario_id": row.get("scenario_id"),
        "repetition": row.get("repetition", 1),
        "name": row.get("name"),
        "answer": str(row.get("answer") or ""),
        "tool_results": row.get("tool_results") or [],
        "deterministic_quality": quality,
        "deterministic_passed": bool(quality.get("quality_passed")),
        "run_id": row.get("run_id"),
    }


def _extract_answer(response: Any) -> str:
    action = getattr(response, "action", None)
    content = getattr(action, "content", None)
    if not isinstance(content, str) or not content.strip():
        raise ValueError("judge model did not return text JSON")
    return content


async def _judge_one(
    adapter: DeepSeekAnthropicAdapter,
    *,
    item: dict[str, Any],
    scenario: dict[str, Any],
    spec: dict[str, Any],
    judge_rubric: dict[str, Any],
    timeout_seconds: float,
) -> dict[str, Any]:
    prompt = build_judge_prompt(
        scenario={"catalog": scenario, "quality_spec": spec},
        rubric=judge_rubric,
        answer=item["answer"],
        tool_results=[value for value in item["tool_results"] if isinstance(value, dict)],
        deterministic_quality=item["deterministic_quality"],
    )
    system = (
        "你是一个严格但公平的中文租房 Agent 质量评审员。"
        "只返回符合要求的 JSON，不输出思维链。"
    )
    started = time.perf_counter()
    last_error = "unknown judge error"
    for attempt in range(2):
        try:
            response = await asyncio.wait_for(
                adapter.respond(
                    messages=(Message.user(prompt),),
                    context=ContextSnapshot(
                        messages=(),
                        tool_schemas=(),
                        blocks=(),
                        provider_names=("deepseek_judge",),
                    ),
                    options={
                        "system": system,
                        "max_tokens": 1200 if attempt == 0 else 1800,
                    },
                ),
                timeout=timeout_seconds,
            )
            raw_text = _extract_answer(response)
            parsed = parse_judge_response(raw_text, rubric=judge_rubric)
            usage = getattr(response, "usage", None)
            return {
                "status": "completed",
                "judge": parsed,
                "raw_response": raw_text,
                "attempts": attempt + 1,
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "usage": {
                    "input_tokens": getattr(usage, "input_tokens", None),
                    "output_tokens": getattr(usage, "output_tokens", None),
                    "usage_status": "available" if usage else "unavailable",
                },
            }
        except Exception as exc:  # noqa: BLE001 - isolate one scenario failure
            last_error = str(exc)[:500]
    return {
        "status": "judge_error",
        "judge": None,
        "raw_response": None,
        "attempts": 2,
        "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        "usage": {
            "input_tokens": None,
            "output_tokens": None,
            "usage_status": "unavailable",
        },
        "error": last_error,
    }


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    completed = [
        row for row in rows
        if row.get("status") == "completed" and row.get("judge")
    ]
    averages: dict[str, float] = {}
    for name in JUDGE_DIMENSIONS:
        values = [float(row["judge"]["scores"][name]) for row in completed]
        if values:
            averages[name] = round(sum(values) / len(values), 4)
    overall = [float(row["judge"]["overall_score"]) for row in completed]
    usage_rows = [row.get("usage") or {} for row in rows]
    usage_complete = bool(usage_rows) and all(
        item.get("input_tokens") is not None and item.get("output_tokens") is not None
        for item in usage_rows
        if item.get("usage_status") == "available"
    ) and all(item.get("usage_status") == "available" for item in usage_rows)
    usage_summary = {
        "model_calls": sum(int(row.get("attempts") or 1) for row in rows),
        "input_tokens": (
            sum(int(item["input_tokens"]) for item in usage_rows)
            if usage_complete else None
        ),
        "output_tokens": (
            sum(int(item["output_tokens"]) for item in usage_rows)
            if usage_complete else None
        ),
        "usage_status": "available" if usage_complete else "partial_or_unavailable",
        "cost_status": "not_configured",
    }
    return {
        "scenario_count": len(rows),
        "completed_count": len(completed),
        "judge_error_count": len(rows) - len(completed),
        "advisory_passed": sum(
            bool(row["judge"]["advisory_pass"]) for row in completed
        ),
        "average_scores": averages,
        "average_overall_score": round(sum(overall) / len(overall), 4)
        if overall else None,
        "judge_status": "enabled",
        "judge_is_advisory": True,
        "usage_summary": usage_summary,
    }


async def _run(args: argparse.Namespace) -> int:
    source = json.loads(args.input.read_text(encoding="utf-8"))
    judge_rubric = json.loads(args.rubric.read_text(encoding="utf-8"))
    catalog = _load_catalog()
    specs = _load_specs(
        PROJECT_ROOT / "data" / "eval" / "strategy_quality_rubric_v1.json"
    )
    source_rows = [
        _safe_result(value)
        for value in source.get("results", [])
        if isinstance(value, dict)
    ]
    selected = set(args.scenario or ())
    if selected:
        source_rows = [row for row in source_rows if row["scenario_id"] in selected]
    if args.limit is not None:
        source_rows = source_rows[: args.limit]
    if not source_rows:
        raise SystemExit("no matching saved results")

    adapter = DeepSeekAnthropicAdapter.from_env(dotenv_path=PROJECT_ROOT / ".env")
    rows: list[dict[str, Any]] = []
    for item in source_rows:
        scenario_id = str(item["scenario_id"])
        if scenario_id not in catalog or scenario_id not in specs:
            rows.append({
                **item,
                "status": "input_error",
                "error": "missing catalog or quality spec",
            })
            continue
        result = await _judge_one(
            adapter,
            item=item,
            scenario=catalog[scenario_id],
            spec=specs[scenario_id],
            judge_rubric=judge_rubric,
            timeout_seconds=args.timeout_seconds,
        )
        rows.append({**item, **result})
        print(
            json.dumps(
                {"scenario_id": scenario_id, "status": result["status"]},
                ensure_ascii=False,
            ),
            flush=True,
        )

    config = {
        "input": str(args.input),
        "rubric": str(args.rubric),
        "timeout_seconds": args.timeout_seconds,
        "max_tokens": 1200,
        "scenario_ids": [row["scenario_id"] for row in source_rows],
    }
    provenance = {
        **git_provenance(PROJECT_ROOT),
        "provider": "deepseek",
        "model": adapter.config.model,
        "judge_rubric_version": judge_rubric.get("version"),
        "judge_rubric_sha256": sha256_file(args.rubric),
        "source_report": str(args.input),
        "source_report_sha256": sha256_file(args.input),
        "experiment_config_sha256": sha256_json(config),
        "source_provenance": source.get("provenance", {}),
        "cost_status": "not_configured",
    }
    payload = {
        "evaluation_kind": "strategy_quality_llm_judge",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provenance": provenance,
        "summary": _summary(rows),
        "results": rows,
        "limitations": [
            "LLM-as-Judge is advisory and not a sole engineering or factual correctness gate",
            "The judge uses the configured DeepSeek model and may share model-family bias with the answer runs",
            "cost_status is not_configured; token usage is retained when the provider returns it",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    summary = payload["summary"]
    lines = [
        "# DeepSeek LLM-as-Judge Strategy Report",
        "",
        "- provider: `deepseek`",
        f"- model: `{adapter.config.model}`",
        f"- source: `{args.input}`",
        f"- rubric: `{judge_rubric.get('version')}`",
        f"- scenarios: `{summary['completed_count']}/{summary['scenario_count']}` completed",
        f"- advisory_passed: `{summary['advisory_passed']}/{summary['completed_count']}`",
        f"- average_overall_score: `{summary['average_overall_score']}/4`",
        "- judge_status: `enabled (advisory)`",
        f"- usage: `{summary['usage_summary']['model_calls']} model calls, "
        f"{summary['usage_summary']['input_tokens']} input tokens, "
        f"{summary['usage_summary']['output_tokens']} output tokens`",
        "- cost_status: `not_configured`",
        "",
        "## Dimension averages",
        "",
        "| dimension | average / 4 |",
        "| --- | ---: |",
    ]
    lines.extend(
        f"| {name} | {value:.2f} |"
        for name, value in summary["average_scores"].items()
    )
    lines.extend([
        "",
        "## Scenario results",
        "",
        "| scenario | score | pass | status | summary |",
        "| --- | ---: | --- | --- | --- |",
    ])
    for row in rows:
        judge = row.get("judge") or {}
        summary_text = str(
            judge.get("summary") or row.get("error") or ""
        ).replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| {row['scenario_id']} | {judge.get('overall_score', 'n/a')} | "
            f"{judge.get('advisory_pass', 'n/a')} | {row.get('status')} | "
            f"{summary_text[:180]} |"
        )
    args.output.with_suffix(".md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print(json.dumps({"output": str(args.output), **summary}, ensure_ascii=False))
    return 0 if summary["judge_error_count"] == 0 else 2


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--rubric", type=Path, default=DEFAULT_RUBRIC)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--scenario", action="append", help="scenario ID; repeatable")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--timeout-seconds", type=float, default=60.0)
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
