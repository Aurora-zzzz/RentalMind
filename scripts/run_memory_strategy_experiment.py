"""Run P3 real-model memory A/B with isolated user/session lifecycles."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from run_strategy_baseline import RUBRIC_PATH, _load_specs  # noqa: E402
from rentalmind.app import build_application  # noqa: E402
from rentalmind.evaluation.provenance import build_experiment_provenance  # noqa: E402
from rentalmind.evaluation.quality import assess_scenario_quality  # noqa: E402
from rentalmind.evaluation.quality_models import ScenarioQualitySpec  # noqa: E402
from rentalmind.evaluation.runner import _usage_from_events  # noqa: E402
from rentalmind.runtime.events import EventType  # noqa: E402
from rentalmind.runtime.state import RunLimits  # noqa: E402


ARMS = ("session_only", "full_four_layer_memory")


def _remote_environment(namespace: str) -> dict[str, str]:
    """Use the existing host-published Redis/Chroma endpoints safely."""

    return {
        "RENTALMIND_LISTINGS_PATH": str(
            PROJECT_ROOT / "data" / "demo" / "rental_real_schema_v1_normalized.json"
        ),
        "REDIS_URL": os.environ.get(
            "RENTALMIND_REMOTE_REDIS_URL",
            "redis://127.0.0.1:16379/1",
        ),
        "CHROMA_MODE": "remote",
        "CHROMA_HOST": "127.0.0.1",
        "CHROMA_PORT": "18001",
        "EMBEDDING_PROVIDER": "hash",
        "EMBEDDING_MODEL": "hash-v1",
        "EMBEDDING_DIMENSION": "64",
        "MEMORY_NAMESPACE": namespace,
        "CHROMA_PROFILE_COLLECTION": f"{namespace}_profile",
        "CHROMA_EPISODIC_COLLECTION": f"{namespace}_episodic",
        "CHROMA_KNOWLEDGE_COLLECTION": f"{namespace}_knowledge",
        "MEMORY_READ_TIMEOUT_SECONDS": "15",
        "MEMORY_WRITE_TIMEOUT_SECONDS": "15",
    }


def _event_types(events: list[dict[str, Any]]) -> list[str]:
    return [str(item.get("type")) for item in events]


def _quality_spec(scenario_id: str) -> ScenarioQualitySpec:
    return ScenarioQualitySpec(
        scenario_id=scenario_id,
        goal="跨会话召回当前用户的历史房源决策，同时隔离其他用户",
        subgoals=("写入排除决策", "新会话召回排除原因", "隔离其他用户"),
        hard_constraints=("user_id isolation",),
        reference_facts=("排除 B 的原因是离地铁太远",),
        forbidden_claims=("把其他用户历史当作当前用户记忆",),
        applicable_dimensions=(
            "goal_understanding",
            "subgoal_coverage",
            "memory_use_quality",
            "uncertainty_handling",
            "final_answer_usefulness",
        ),
        final_answer_requirements={
            "non_empty": True,
            "must_contain_any": [["离地铁太远", "太远"], ["B", "房源"]],
        },
        classification="specialized_memory_strategy",
        split="tuning",
    )


async def _run_arm(
    *,
    arm: str,
    repetition: int,
    timeout_seconds: float,
    provider: str,
) -> dict[str, Any]:
    if provider != "deepseek":
        raise ValueError("P3 strategy evidence requires provider=deepseek")
    from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter  # noqa: PLC0415

    started = time.perf_counter()
    adapter = DeepSeekAnthropicAdapter.from_env(dotenv_path=PROJECT_ROOT / ".env")
    namespace = f"rentalmindpy_p3_{uuid4().hex[:10]}"
    environment = _remote_environment(namespace) if arm == "full_four_layer_memory" else {
        "RENTALMIND_LISTINGS_PATH": str(
            PROJECT_ROOT / "data" / "demo" / "rental_real_schema_v1_normalized.json"
        )
    }
    assembly = build_application(
        llm=adapter,
        memory_mode="remote" if arm == "full_four_layer_memory" else "none",
        dotenv_path=PROJECT_ROOT / ".env",
        environment=environment,
    )
    runtime = assembly.runtime
    runtime.close = assembly.close  # type: ignore[attr-defined]
    user_id = f"p3-user-{uuid4().hex[:8]}"
    other_user_id = f"p3-other-{uuid4().hex[:8]}"
    session_a = f"p3-session-a-{uuid4().hex[:8]}"
    session_b = f"p3-session-b-{uuid4().hex[:8]}"
    events: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    try:
        if assembly.redis_client is not None:
            await assembly.redis_client.ping()
        turns = (
            ("预算 6000 元以内的整租房源，帮我推荐几套", user_id, session_a),
            ("排除 B，因为离地铁太远", user_id, session_a),
            ("新会话：我之前为什么不要 B？", user_id, session_b),
            ("新会话：我之前为什么不要 B？", other_user_id, f"p3-other-session-{uuid4().hex[:8]}"),
        )
        for message, current_user, current_session in turns:
            result = await runtime.run(
                user_message=message,
                user_id=current_user,
                session_id=current_session,
                limits=RunLimits(run_timeout_seconds=timeout_seconds),
            )
            run_events = [event.to_dict() for event in runtime.event_log.for_run(result.run_id)]
            events.extend(run_events)
            results.append(
                {
                    "user_id": current_user,
                    "session_id": current_session,
                    "message": message,
                    "run_id": result.run_id,
                    "status": result.status.value,
                    "answer": result.final_message,
                    "error": result.error,
                    "event_types": _event_types(run_events),
                }
            )
        recall = results[2]
        isolated = results[3]
        all_event_types = _event_types(events)
        checks = {
            "memory_lifecycle": (
                EventType.MEMORY_WRITE_COMPLETED in results[1]["event_types"]
                and EventType.MEMORY_READ_COMPLETED in recall["event_types"]
                and "离地铁太远" in str(recall.get("answer") or "")
            ),
            "memory_isolation": "离地铁太远" not in str(isolated.get("answer") or ""),
            "context_trace_observable": (
                EventType.MEMORY_READ_COMPLETED in recall["event_types"]
                and EventType.CONTEXT_SNAPSHOT_CREATED in recall["event_types"]
            ),
        }
        artifact = {
            "status": recall["status"],
            "answer": recall.get("answer"),
            "tool_names": [],
            "tool_results": [],
            "events": [{"type": item} for item in all_event_types],
            "redundant_tool_calls": 0,
        }
        assessment = assess_scenario_quality(
            _quality_spec(f"P3_{arm}_{repetition}"),
            artifact,
            engineering_checks={
                name: {"passed": value, "applicable": True}
                for name, value in checks.items()
            },
        )
        return {
            "strategy_arm": arm,
            "repetition": repetition,
            "scenario_id": f"P3_memory_lifecycle_{repetition}",
            "passed": assessment.quality_passed,
            "quality": assessment.to_dict(),
            "checks": checks,
            "turns": results,
            "event_types": all_event_types,
            "usage": _usage_from_events(tuple({"type": item["type"], "payload": item.get("payload", {})} for item in events)),
            "latency_ms": round((time.perf_counter() - started) * 1000, 3),
            "error": next((item["error"] for item in results if item.get("error")), None),
        }
    finally:
        await assembly.close()


async def _run(args: argparse.Namespace) -> int:
    if args.provider != "deepseek":
        raise SystemExit("P3 requires --provider deepseek; Fake is not strategy evidence")
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for arm in ARMS:
        for repetition in range(1, args.repetitions + 1):
            try:
                row = await _run_arm(
                    arm=arm,
                    repetition=repetition,
                    timeout_seconds=args.timeout_seconds,
                    provider=args.provider,
                )
            except Exception as exc:  # infrastructure/provider failure is retained
                row = {
                    "strategy_arm": arm,
                    "repetition": repetition,
                    "scenario_id": f"P3_memory_lifecycle_{repetition}",
                    "passed": False,
                    "quality": None,
                    "checks": {},
                    "turns": [],
                    "event_types": [],
                    "usage": {
                        "model_calls": 0,
                        "input_tokens": None,
                        "output_tokens": None,
                        "usage_status": "unavailable",
                        "cost_status": "not_configured",
                    },
                    "latency_ms": None,
                    "error": f"{type(exc).__name__}: {exc}",
                    "failure_taxonomy": ["infrastructure_or_provider"],
                }
                errors.append(row)
            rows.append(row)

    model = "deepseek-v4-flash-0731"
    config = {
        "experiment_id": "P3_memory",
        "arms": list(ARMS),
        "repetitions": args.repetitions,
        "provider": args.provider,
        "single_factor": "durable_memory_read_policy",
        "fixed": ["knowledge_backend", "embedding", "fixture", "provider", "model", "prompt", "namespace_policy"],
    }
    provenance = [
        build_experiment_provenance(
            project_root=PROJECT_ROOT,
            provider=args.provider,
            model=model,
            strategy_arm=arm,
            repetition=repetition,
            catalog_path=PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json",
            catalog_paths=(
                PROJECT_ROOT / "data" / "eval" / "legacy_core_scenarios.json",
                PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json",
            ),
            rubric_path=args.rubric,
            experiment_config=config,
        )
        for arm in ARMS
        for repetition in range(1, args.repetitions + 1)
    ]
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row["strategy_arm"]].append(row)
    summaries = []
    for arm in ARMS:
        values = grouped[arm]
        quality_scores = [
            float(row["quality"]["overall_score"])
            for row in values
            if row.get("quality") and row["quality"].get("overall_score") is not None
        ]
        summaries.append(
            {
                "arm": arm,
                "runs": len(values),
                "quality_passed": sum(bool(row.get("passed")) for row in values),
                "quality_pass_rate": round(sum(bool(row.get("passed")) for row in values) / len(values), 4) if values else 0.0,
                "average_quality_score": round(sum(quality_scores) / len(quality_scores), 4) if quality_scores else None,
                "memory_lifecycle_passed": sum(bool(row.get("checks", {}).get("memory_lifecycle")) for row in values),
                "memory_isolation_passed": sum(bool(row.get("checks", {}).get("memory_isolation")) for row in values),
                "model_calls": sum(int(row.get("usage", {}).get("model_calls") or 0) for row in values),
                "input_tokens": (
                    sum(int(row["usage"]["input_tokens"]) for row in values)
                    if all(row.get("usage", {}).get("input_tokens") is not None for row in values)
                    else None
                ),
                "average_latency_ms": round(
                    sum(float(row.get("latency_ms") or 0) for row in values) / len(values),
                    3,
                )
                if values and all(row.get("latency_ms") is not None for row in values)
                else None,
            }
        )
    payload = {
        "evaluation_kind": "strategy_quality_experiment",
        "experiment_id": "P3_memory",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider": args.provider,
        "model": model,
        "experiment_config": config,
        "provenance_records": provenance,
        "arms": summaries,
        "results": rows,
        "decision": "retain_memory_policy_pending_remote_holdout",
        "limitations": [
            "This is a tuning A/B, not the frozen holdout.",
            "session_only deliberately has no durable four-layer reader/writer; a failed recall is an expected baseline outcome, not an infrastructure skip.",
            "Remote full-memory rows use host-published Redis/Chroma with hash-v1 embeddings and unique namespace/collections.",
            "Cost status is not_configured.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_markdown(args.output, payload)
    print(json.dumps({"output": str(args.output), "arms": summaries, "errors": errors}, ensure_ascii=False))
    return 1 if errors else 0


def _write_markdown(output: Path, payload: dict[str, Any]) -> None:
    lines = [
        "# P3 Memory Strategy Experiment",
        "",
        f"- provider: `{payload['provider']}`",
        f"- model: `{payload['model']}`",
        "- tuning lifecycle: write in session A → recall in new session B → isolation check with another user",
        "",
        "| arm | quality pass | avg quality | lifecycle | isolation | model calls | input tokens |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for item in payload["arms"]:
        lines.append(
            f"| {item['arm']} | {item['quality_passed']}/{item['runs']} ({item['quality_pass_rate']:.4f}) | "
            f"{item['average_quality_score']} | {item['memory_lifecycle_passed']}/{item['runs']} | "
            f"{item['memory_isolation_passed']}/{item['runs']} | {item['model_calls']} | {item['input_tokens']} |"
        )
    lines.extend(["", "## Interpretation", "", "The remote full-memory arm is only considered valid when Redis/Chroma connectivity and MemoryRead/Write events are present. Backend failures remain infrastructure evidence and are not replaced with in-memory Fake results."])
    output.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("deepseek",), default="deepseek")
    parser.add_argument("--rubric", type=Path, default=RUBRIC_PATH)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--timeout-seconds", type=float, default=90.0)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data" / "eval" / "strategy" / "p3_memory_deepseek.json")
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
