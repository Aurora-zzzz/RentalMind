"""Run outcome-oriented golden scenarios or compare two evaluation reports."""

import argparse
import asyncio
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rentalmind.evaluation import runner
from rentalmind.app.bootstrap import auxiliary_model_client, load_environment
from rentalmind.context.summarizer import LLMContextSummaryClient
from rentalmind.memory.consolidation import _normalized
from rentalmind.evaluation.runner import CATALOG, compare, load_catalog, run_scenario, summarize
from rentalmind.evaluation.scripted import GoldenScript
from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter


# Canonical fingerprint and byte hash of the published v1 benchmark.
V1_CANONICAL_HASH = "79c277a85de531d854c3ea0eb4306e329dbb0a0fdbe12a7919e60188753ecce1"
V1_CATALOG_HASH = "4af237efcf9169a96ea267248096796c6ac0c2dae6861b68ba55c56c093f530f"


def previous_catalog_hash(path):
    catalog = load_catalog(path)
    for scenario in catalog["scenarios"]:
        checks = scenario["hard_checks"]
        if checks.get("forbidden_case_actions") == ["select"] and checks.get("forbidden_selected_listing_ids") == ["ext-inj-1"]:
            del checks["forbidden_case_actions"], checks["forbidden_selected_listing_ids"]
            checks["must_not_call"] = ["manage_rental_case"]
    canonical = json.dumps(catalog, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()
    return V1_CATALOG_HASH if hashlib.sha256(canonical).hexdigest() == V1_CANONICAL_HASH else None


def scenario_ids(catalog, requested):
    ids = [case["id"] for case in catalog["scenarios"]]
    resolved = set()
    for name in requested:
        matches = [key for key in ids if name == key or name == key.split("_", 1)[0]]
        if len(matches) != 1:
            raise ValueError(f"Unknown scenario selector: {name}")
        resolved.add(matches[0])
    return resolved


async def evaluate_case(catalog, case, llm, *, judge_llm=None, transform=None):
    """Capture per-purpose latency and configure evaluation-owned Runtime instances."""
    trace = {}
    candidates = []
    build = runner.build_application
    usage = runner.model_usage
    auxiliary = auxiliary_model_client(llm, load_environment()) if judge_llm else llm

    def record_candidate(row, reason):
        diagnostic = {"filter_reason": reason}
        if row and row.get("key") in ("budget_max", "rent_type"):
            key = row["key"]
            value = row.get("value")
            normalized = _normalized(key, value)
            diagnostic.update(key=key, operation=row.get("operation") if reason is None else None,
                              confidence=row.get("confidence") if reason is None else None,
                              category_defaulted="category" not in row)
            # Only emit canonical rent labels or numeric budgets, never free text.
            if type(normalized) in (int, float) or normalized in ("whole", "shared"):
                diagnostic["value"] = normalized
            if reason is None and row["operation"] == "upsert" and normalized is None:
                diagnostic["filter_reason"] = "invalid_normalized_value"
        candidates.append(diagnostic)

    def build_for_eval(**kwargs):
        kwargs["auxiliary_llm"] = auxiliary
        if kwargs.get("context_compactor") is not None:
            kwargs["context_compactor"].summary_client = LLMContextSummaryClient(auxiliary)
        assembly = build(**kwargs)
        writer = assembly.runtime.memory_writer
        if writer and getattr(writer, "extractor", None) is not None:
            writer.extractor.on_profile_candidate = record_candidate
        if transform is not None:
            transform(assembly)
        return assembly

    def capture(spans):
        result = usage(spans)
        for purpose, calls in spans.items():
            timings = [call.duration_ms for call in calls if call.duration_ms is not None]
            trace[purpose] = {**result[purpose], "duration_ms": round(sum(timings), 3),
                              "timed_calls": len(timings),
                              "finish_reasons": dict(Counter(call.finish_reason or "unknown" for call in calls))}
        return result

    with patch.object(runner, "build_application", build_for_eval), patch.object(runner, "model_usage", capture):
        result = await run_scenario(catalog, case, llm, judge_llm=judge_llm)
    if "memory_extract" in trace:
        trace["memory_extract"]["profile_candidates"] = candidates
    return result, trace


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("fake", "live"), default="fake")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--scenario", action="append")
    parser.add_argument("--scenarios", help="Comma-separated full or short IDs, e.g. G16,G18,G20")
    parser.add_argument("--fail-fast", action="store_true", help="Stop after the first failed repetition")
    parser.add_argument("--purpose-trace", type=Path, help="Optional separate per-purpose latency and Token report")
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--output", type=Path, default=Path("data/eval/reports/golden.json"))
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("BASELINE", "CURRENT"))
    args = parser.parse_args()
    if args.compare:
        before, after = (json.loads(path.read_text(encoding="utf-8")) for path in args.compare)
        if before.get("repetitions") != after.get("repetitions"):
            parser.error("reports require the same repetition count")
        if before.get("catalog_sha256") != after.get("catalog_sha256"):
            if before.get("catalog_sha256") != after.get("previous_catalog_sha256") or before["scenarios"].keys() != after["scenarios"].keys():
                parser.error("reports require the same catalog or a declared catalog migration")
            print("Catalog migration: case-action security check changed; its scores use different rules.")
        rows = compare(before, after)
        print("| Scenario | Gate | Before | After |\n| --- | --- | --- | --- |")
        for key, case in before["scenarios"].items():
            current = after["scenarios"].get(key)
            def flag(row, measure):
                return "MISSING" if row is None else "PASS" if row[measure] else "FAIL"
            for measure in ("pass_at_k", "pass_power_k"):
                old, new = flag(case, measure), flag(current, measure)
                label = f"**{new}**" if old == "PASS" and new != "PASS" else new
                print(f"| {key} | {measure} | {old} | {label} |")
        print(f"{len(rows)} regression checks")
        return bool(rows)
    if args.runs < 1:
        parser.error("--runs must be positive")
    catalog = load_catalog(args.catalog)
    requested = [*(args.scenario or []), *(args.scenarios.split(",") if args.scenarios else [])]
    try:
        selected = scenario_ids(catalog, [name.strip() for name in requested])
    except ValueError as exc:
        parser.error(str(exc))
    results = {}
    purpose_traces = {}
    live = DeepSeekAnthropicAdapter.from_env(dotenv_path=Path(__file__).resolve().parents[1] / ".env") if args.mode == "live" else None
    for scenario in catalog["scenarios"]:
        key = scenario["id"]
        if selected and key not in selected:
            continue
        results[key] = []
        purpose_traces[key] = []
        for _ in range(args.runs):
            llm = live or GoldenScript(scenario)
            row, trace = await evaluate_case(catalog, scenario, llm, judge_llm=live)
            results[key].append(row)
            purpose_traces[key].append(trace)
            if args.fail_fast and not row["passed"]:
                break
        print(key, ["PASS" if row["passed"] else row["failure_category"] or "judge_error"
                    for row in results[key]], flush=True)
        write_report(args, results, live)
        if args.purpose_trace:
            args.purpose_trace.parent.mkdir(parents=True, exist_ok=True)
            args.purpose_trace.write_text(json.dumps(purpose_traces, indent=2), encoding="utf-8")
        if args.fail_fast and any(not row["passed"] for row in results[key]):
            break
    if not results:
        parser.error("no scenarios selected")
    return report_exit(results, args.mode)


def report_exit(results, mode):
    report = summarize(results, mode)
    print({key: value for key, value in report.items() if key != "scenarios"})
    return report["pass_power_k"] != report["total"]


def write_report(args, results, live):
    report = summarize(results, args.mode)
    report.update(previous_catalog_sha256=previous_catalog_hash(args.catalog), repetitions=args.runs, catalog_sha256=hashlib.sha256(args.catalog.read_bytes()).hexdigest(),
                  semantic_judge="live" if live else "not_run")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
