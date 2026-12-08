"""Run the frozen strategy holdout once without using it for tuning.

The holdout manifest is intentionally separate from the 30-case tuning catalog.
The H05 preference-correction case uses a dedicated two-run profile read-back;
other cases use the canonical generic runner.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from rentalmind.evaluation.legacy import load_agent_scenarios  # noqa: E402
from rentalmind.evaluation.models import Scenario  # noqa: E402
from rentalmind.evaluation.provenance import build_experiment_provenance, sha256_file  # noqa: E402
from rentalmind.evaluation.quality import assess_scenario_quality  # noqa: E402
from rentalmind.evaluation.quality_models import ScenarioQualitySpec  # noqa: E402
from rentalmind.evaluation.runner import RuntimeScenarioRunner  # noqa: E402
from rentalmind.app import build_application  # noqa: E402
from rentalmind.evaluation.memory_lifecycle import InMemoryLifecycleStores  # noqa: E402
from rentalmind.memory.models import MemoryQuery  # noqa: E402
from rentalmind.memory.config import MemoryConfig  # noqa: E402
from rentalmind.memory.policy import DefaultMemoryQueryPolicy  # noqa: E402
from rentalmind.memory.reader import DefaultMemoryReader  # noqa: E402
from rentalmind.memory.writer import DefaultMemoryWriter  # noqa: E402
from rentalmind.runtime.state import RunLimits  # noqa: E402

from run_strategy_baseline import _load_specs, _quality_payload  # noqa: E402


HOLDOUT_PATH = PROJECT_ROOT / "data" / "eval" / "strategy_holdout_v1.json"
RUBRIC_PATH = PROJECT_ROOT / "data" / "eval" / "strategy_quality_rubric_v1.json"


def _load_holdout(path: Path) -> list[dict[str, Any]]:
    value = json.loads(path.read_text(encoding="utf-8"))
    scenarios = value.get("scenarios")
    if not isinstance(scenarios, list):
        raise ValueError("holdout scenarios must be a list")
    return [dict(item) for item in scenarios]


def _materialize(item: dict[str, Any], source: Scenario) -> Scenario:
    turns = tuple(str(turn) for turn in item.get("input", {}).get("turns", ()) if str(turn).strip())
    if not turns:
        raise ValueError(f"holdout {item.get('scenario_id')} has no turns")
    holdout_id = str(item["scenario_id"])
    return replace(
        source,
        scenario_id=holdout_id,
        name=f"{holdout_id}: {source.name}",
        turns=turns,
        session_id=f"strategy-holdout-v1-{holdout_id}",
        contract_source="strategy_holdout_v1",
    )


async def _run(args: argparse.Namespace) -> int:
    holdout_items = _load_holdout(args.holdout)
    source_scenarios = {item.scenario_id: item for item in load_agent_scenarios()}
    specs = _load_specs(args.rubric)
    executable: list[tuple[dict[str, Any], Scenario]] = []
    skipped: list[dict[str, Any]] = []
    specialized: list[tuple[dict[str, Any], Scenario]] = []
    for item in holdout_items:
        source_id = str(item.get("source_scenario_id") or "")
        source = source_scenarios.get(source_id)
        if source is None:
            raise ValueError(f"holdout {item.get('scenario_id')} references unknown source {source_id}")
        if item["scenario_id"] == "H05_memory_preference_correction":
            specialized.append((item, _materialize(item, source)))
            continue
        executable.append((item, _materialize(item, source)))

    if args.provider == "fake":
        from run_eval import _factory as factory  # noqa: PLC0415

        runtime_factory = factory
        model = "ScriptedFakeLLM"
    else:
        from run_deepseek_eval import _factory as factory  # noqa: PLC0415
        from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter  # noqa: PLC0415

        adapter = DeepSeekAnthropicAdapter.from_env(dotenv_path=PROJECT_ROOT / ".env")
        model = adapter.config.model

        def runtime_factory(scenario):
            return factory(scenario, memory_mode=args.memory_mode)

    runner = RuntimeScenarioRunner(
        runtime_factory,
        run_limits_factory=lambda _scenario: RunLimits(run_timeout_seconds=args.timeout_seconds),
    )
    report = await runner.evaluate([scenario for _, scenario in executable])
    results: list[dict[str, Any]] = []
    by_id = {item.scenario_id: item for item in report.results}
    for item, scenario in executable:
        source_spec = specs[scenario.metadata.get("source_scenario_id", item["source_scenario_id"])]
        holdout_spec = replace(
            source_spec,
            scenario_id=scenario.scenario_id,
            split="holdout",
            source_scenario_id=item["source_scenario_id"],
        )
        payload = _quality_payload(by_id[scenario.scenario_id], {scenario.scenario_id: holdout_spec}, repetition=1)
        payload["holdout_coverage"] = item.get("coverage", [])
        results.append(payload)
    if specialized:
        for item, scenario in specialized:
            results.append(
                await _run_preference_correction(
                item=item,
                scenario=scenario,
                provider=args.provider,
                memory_mode=args.memory_mode,
                timeout_seconds=args.timeout_seconds,
                )
            )
    results.extend(skipped)

    legacy_catalog = PROJECT_ROOT / "data" / "eval" / "legacy_core_scenarios.json"
    experiment_config = {
        "holdout_path": str(args.holdout),
        "holdout_sha256": sha256_file(args.holdout),
        "timeout_seconds": args.timeout_seconds,
        "memory_mode": args.memory_mode,
        "h05_memory_backend": "in_memory_injected",
        "executed_scenarios": [item["scenario_id"] for item, _ in executable + specialized],
        "skipped_scenarios": [item["scenario_id"] for item in skipped],
    }
    provenance = build_experiment_provenance(
        project_root=PROJECT_ROOT,
        provider=args.provider,
        model=model,
        strategy_arm="current",
        repetition=1,
        catalog_path=PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json",
        catalog_paths=(legacy_catalog, PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json"),
        rubric_path=args.rubric,
        experiment_config=experiment_config,
    )
    payload = {
        "evaluation_kind": "strategy_holdout_before_baseline",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "holdout_version": "strategy-holdout-v1",
        "holdout_sha256": sha256_file(args.holdout),
        "provenance": provenance,
        "summary": {
            "total": len(holdout_items),
            "executed": len(executable) + len(specialized),
            "not_run": len(skipped),
            "quality_passed": sum(bool(item.get("quality", {}).get("quality_passed")) for item in results),
        },
        "results": results,
        "limitations": [
            "Holdout is an acceptance set and must not be used for P1-P6 tuning.",
            "H05 uses a dedicated two-run preference correction adapter with injected in-memory four-layer stores; it does not prove Redis/Chroma availability.",
            "Other holdout quality specs inherit the source rubric and are marked as proxy evidence until dedicated adapters exist.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), **payload["summary"]}, ensure_ascii=False))
    return 0


async def _run_preference_correction(
    *,
    item: dict[str, Any],
    scenario: Scenario,
    provider: str,
    memory_mode: str,
    timeout_seconds: float,
) -> dict[str, Any]:
    """Evaluate H05 through two real Runtime runs and a profile read-back."""

    if provider == "fake":
        from run_eval import _factory as factory  # noqa: PLC0415
        runtime, _llm = factory(scenario)
    else:
        from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter  # noqa: PLC0415

        adapter = DeepSeekAnthropicAdapter.from_env(dotenv_path=PROJECT_ROOT / ".env")
        memory_config = MemoryConfig()
        lifecycle_stores = InMemoryLifecycleStores()
        stores = lifecycle_stores.as_stores()
        memory_reader = DefaultMemoryReader(
            stores,
            policy=DefaultMemoryQueryPolicy(memory_config),
            config=memory_config,
        )
        memory_writer = DefaultMemoryWriter(stores, config=memory_config)
        assembly = build_application(
            llm=adapter,
            memory_mode="none",
            dotenv_path=PROJECT_ROOT / ".env",
            environment={
                "RENTALMIND_LISTINGS_PATH": str(
                    PROJECT_ROOT / "data" / "demo" / "rental_real_schema_v1_normalized.json"
                )
            },
            memory_reader=memory_reader,
            memory_writer=memory_writer,
        )
        runtime = assembly.runtime
        runtime.close = assembly.close  # type: ignore[attr-defined]
        _llm = adapter
    try:
        first = await runtime.run(
            user_message=scenario.turns[0],
            user_id=scenario.user_id,
            session_id=scenario.session_id,
            limits=RunLimits(run_timeout_seconds=timeout_seconds),
        )
        second = await runtime.run(
            user_message=scenario.turns[1],
            user_id=scenario.user_id,
            session_id=scenario.session_id,
            limits=RunLimits(run_timeout_seconds=timeout_seconds),
        )
        reader = getattr(runtime, "memory_reader", None)
        memory_result = None
        if reader is not None:
            memory_result = await reader.read(
                MemoryQuery(
                    user_id=scenario.user_id,
                    session_id=scenario.session_id,
                    query_text=scenario.turns[1],
                )
            )
        profile = memory_result.profile if memory_result is not None else None
        preferences = tuple(profile.preferences) if profile is not None else ()
        profile_ok = "prefer:电梯房" in preferences and "avoid:顶楼" in preferences
        events = tuple(
            event.to_dict()
            for run_id in (first.run_id, second.run_id)
            for event in runtime.event_log.for_run(run_id)
        )
        spec = ScenarioQualitySpec(
            scenario_id=scenario.scenario_id,
            goal="跨轮次更新用户画像偏好并保留修正后的约束",
            subgoals=("保存电梯偏好", "应用用户更正", "保留不要顶楼"),
            hard_constraints=("prefer:电梯房", "avoid:顶楼"),
            reference_facts=("profile must contain both corrected preferences",),
            forbidden_claims=("已经保存偏好但没有 profile 记录",),
            applicable_dimensions=(
                "goal_understanding",
                "subgoal_coverage",
                "memory_use_quality",
                "final_answer_usefulness",
            ),
            final_answer_requirements={
                "non_empty": True,
                "must_contain_any": [["电梯"], ["顶楼"]],
            },
            classification="specialized_memory_preference",
            split="holdout",
            source_scenario_id=item["source_scenario_id"],
        )
        artifact = {
            "status": second.status.value,
            "answer": second.final_message,
            "tool_names": [],
            "tool_results": [],
            "events": [{"type": value["type"]} for value in events],
            "redundant_tool_calls": 0,
        }
        assessment = assess_scenario_quality(
            spec,
            artifact,
            engineering_checks={
                "memory_lifecycle": {
                    "passed": profile_ok,
                    "applicable": True,
                }
            },
        )
        failed_dimensions = [
            name
            for name, value in assessment.dimensions.items()
            if value.applicable and value.score is not None and value.score < 1.0
        ]
        return {
            "scenario_id": scenario.scenario_id,
            "name": scenario.name,
            "repetition": 1,
            "passed": first.status.value == "completed" and second.status.value == "completed",
            "evaluation_status": "completed",
            "engineering_scores": {
                "two_runs_completed": 1.0 if first.status.value == "completed" and second.status.value == "completed" else 0.0,
            },
            "engineering_checks": {"memory_profile_readback": profile_ok},
            "quality": assessment.to_dict(),
            "failure_taxonomy": ["task_quality"] if failed_dimensions else [],
            "answer": second.final_message,
            "actual_tools": [],
            "requested_tool_names": [],
            "tool_results": [],
            "event_types": [value["type"] for value in events],
            "run_id": second.run_id,
            "latency_ms": 0.0,
            "usage": _usage_from_events(events),
            "profile_preferences": list(preferences),
            "holdout_coverage": item.get("coverage", []),
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001 - preserve an explicit holdout failure
        return {
            "scenario_id": scenario.scenario_id,
            "name": scenario.name,
            "repetition": 1,
            "evaluation_status": "blocked",
            "skip_reason": f"specialized preference runner failed: {type(exc).__name__}: {exc}",
            "failure_taxonomy": ["infrastructure_or_provider"],
        }
    finally:
        close = getattr(runtime, "close", None)
        if close is not None:
            maybe = close()
            if hasattr(maybe, "__await__"):
                await maybe


def _usage_from_events(events: tuple[dict[str, Any], ...]) -> dict[str, Any]:
    calls = 0
    input_tokens = 0
    output_tokens = 0
    available = False
    providers: set[str] = set()
    models: set[str] = set()
    for event in events:
        payload = event.get("payload") or {}
        event_type = event.get("type")
        if event_type == "ModelCallCompleted":
            calls += 1
            usage = payload.get("usage") if isinstance(payload, dict) else None
            metadata = payload.get("provider_metadata") if isinstance(payload, dict) else None
            if isinstance(usage, dict) and ("input_tokens" in usage or "output_tokens" in usage):
                available = True
                input_tokens += int(usage.get("input_tokens") or 0)
                output_tokens += int(usage.get("output_tokens") or 0)
            if isinstance(metadata, dict):
                if metadata.get("provider"):
                    providers.add(str(metadata["provider"]))
                if metadata.get("model"):
                    models.add(str(metadata["model"]))
    return {
        "model_calls": calls,
        "input_tokens": input_tokens if available else None,
        "output_tokens": output_tokens if available else None,
        "usage_status": "available" if available else "unavailable",
        "providers": sorted(providers),
        "models": sorted(models),
        "cost_status": "not_configured",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("fake", "deepseek"), default="fake")
    parser.add_argument("--holdout", type=Path, default=HOLDOUT_PATH)
    parser.add_argument("--rubric", type=Path, default=RUBRIC_PATH)
    parser.add_argument("--timeout-seconds", type=float, default=60.0)
    parser.add_argument("--memory-mode", choices=("none", "remote"), default="none")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data" / "eval" / "strategy" / "p0_holdout_before.json")
    args = parser.parse_args()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
