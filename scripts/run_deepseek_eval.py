"""Run selected evaluation scenarios through the real configured DeepSeek model.

This runner is intentionally opt-in: unlike ``run_eval.py`` it makes paid or
rate-limited provider calls.  It reuses the canonical RuntimeScenarioRunner so
the artifact, EventLog and deterministic boundary checks are identical to the
offline baseline.  A real-model report is stored separately and never replaces
the Fake LLM baseline.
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
from rentalmind.evaluation.legacy import load_agent_scenarios  # noqa: E402
from rentalmind.evaluation.reporter import report_as_markdown  # noqa: E402
from rentalmind.evaluation.runner import RuntimeScenarioRunner  # noqa: E402
from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter  # noqa: E402
from rentalmind.runtime.state import RunLimits  # noqa: E402


class _EvaluationEvidenceProvider:
    """Stable evidence fixture for real-model quality, not a live web source."""

    def __init__(self, *, scenario_id: str, fault_injection: dict[str, object] | None = None) -> None:
        self.scenario_id = scenario_id
        self.fault_injection = dict(fault_injection or {})

    async def search(self, query: str, *, top_k: int) -> dict[str, object]:
        if (
            self.fault_injection.get("target") == "search_public_evidence"
            and self.fault_injection.get("mode") == "raise_timeout"
        ):
            raise TimeoutError("evaluation evidence provider timeout")
        if (
            self.fault_injection.get("target") == "search_public_evidence"
            and self.fault_injection.get("mode") == "return_failure"
        ):
            return {
                "success": False,
                "provider": "eval-fixture",
                "results": [],
                "error_type": "timeout",
                "search_status": "timeout",
                "upstream_success": False,
            }
        # S24 intentionally tests the boundary even when the model drops the
        # user's exact "同名" qualifier while composing the search query.
        # Keep the fixture conservative: only the community-complaint shape is
        # mapped to weak evidence; ordinary listing complaints stay exact.
        if "同名" in query or ("小区" in query and "投诉" in query and "风险" in query):
            return {
                "success": True,
                "provider": "eval-fixture",
                "results": [
                    {
                        "title": "目标小区投诉讨论",
                        "snippet": "目标小区有投诉讨论，但未包含具体房源 ID。",
                        "url": "https://example.test/community/1",
                        "source_site": "example.test",
                        "community": "目标小区",
                    }
                ],
            }
        return {
            "success": True,
            "provider": "eval-fixture",
            "results": [
                {
                    "title": "目标房源公开信息",
                    "snippet": "房源 A 的公开信息候选。",
                    "url": "https://example.test/listing/A",
                    "source_site": "example.test",
                    "listing_id": "A",
                }
            ],
        }


def _knowledge_fault_injector(scenario):
    injection = dict(scenario.fault_injection or {})

    def inject(query: str):
        if (
            injection.get("target") == "search_rental_knowledge"
            and injection.get("mode") == "no_match"
            and (
                injection.get("match") == "any"
                or injection.get("query_marker") in query
            )
        ):
            return injection
        return None

    return inject


def _factory(scenario, *, memory_mode: str):
    adapter = DeepSeekAnthropicAdapter.from_env(
        dotenv_path=PROJECT_ROOT / ".env",
    )
    assembly = build_application(
        llm=adapter,
        memory_mode=memory_mode,
        dotenv_path=PROJECT_ROOT / ".env",
        environment={
            # Real-model quality must be compared against the same fixed
            # normalized fixture as the Fake baseline; the default five-listing
            # demo intentionally has no <=3500 candidates.
            "RENTALMIND_LISTINGS_PATH": str(
                PROJECT_ROOT / "data" / "demo" / "rental_real_schema_v1_normalized.json"
            )
        },
        public_evidence_provider=_EvaluationEvidenceProvider(
            scenario_id=scenario.scenario_id,
            fault_injection=scenario.fault_injection,
        ),
        knowledge_fault_injector=_knowledge_fault_injector(scenario),
    )
    # RuntimeScenarioRunner owns the per-scenario lifecycle.  Expose the
    # assembly cleanup through the existing optional Runtime.close hook so a
    # remote Redis/Chroma client is closed after every real-model case.
    assembly.runtime.close = assembly.close  # type: ignore[attr-defined]
    return assembly.runtime, adapter


async def run(args: argparse.Namespace) -> int:
    scenarios = load_agent_scenarios(args.catalog)
    if args.scenario:
        selected = set(args.scenario)
        scenarios = [item for item in scenarios if item.scenario_id in selected]
    if args.limit is not None:
        scenarios = scenarios[: args.limit]
    if not scenarios:
        raise SystemExit("no matching scenarios")

    provider = "deepseek"
    # Read the adapter's resolved configuration.  ``from_env`` loads the
    # project .env, so looking only at process environment variables could
    # incorrectly label a real run as ``configured-model``.
    model = DeepSeekAnthropicAdapter.from_env(
        dotenv_path=PROJECT_ROOT / ".env",
    ).config.model
    runner = RuntimeScenarioRunner(
        lambda scenario: _factory(scenario, memory_mode=args.memory_mode),
        # DeepSeek has provider latency rather than an unbounded retry budget.
        # Keep the evaluation deadline explicit and finite while allowing the
        # ordered two-tool S28 trajectory to complete on a cold provider call.
        run_limits_factory=lambda _scenario: RunLimits(run_timeout_seconds=60.0),
    )
    report = await runner.evaluate(scenarios)
    output = args.output
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = report.to_dict()
    payload.update(
        {
            "evaluation_kind": "real_model",
            "provider": provider,
            "model": model,
            "memory_mode": args.memory_mode,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "cost_status": "not_configured",
            "note": "真实模型报告；不得与 Fake LLM baseline 混用。",
            "runtime_limits": {"run_timeout_seconds": 60.0},
        }
    )
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    output.with_suffix(".md").write_text(
        "# DeepSeek Real-Model Evaluation\n\n"
        f"- provider: `{provider}`\n- model: `{model}`\n"
        f"- memory_mode: `{args.memory_mode}`\n"
        f"- cost_status: `not_configured`\n\n"
        "- runtime_timeout: `60.0s` (bounded real-model evaluation budget)\n\n"
        + report_as_markdown(report),
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "provider": provider,
                "model": model,
                "total": report.total,
                "passed": report.passed,
                "skipped": report.skipped,
                "pass_rate": report.pass_rate,
                "output": str(output),
            },
            ensure_ascii=False,
        )
    )
    if report.skipped:
        return 2
    return 0 if report.passed == report.total else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--catalog",
        type=Path,
        default=PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json",
    )
    parser.add_argument("--scenario", action="append", help="scenario ID; repeatable")
    parser.add_argument("--limit", type=int)
    parser.add_argument(
        "--memory-mode",
        choices=("none", "remote"),
        default="none",
        help="memory backend; remote requires the configured Redis/Chroma services",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "data" / "eval" / "deepseek_report.json",
    )
    raise SystemExit(asyncio.run(run(parser.parse_args())))
