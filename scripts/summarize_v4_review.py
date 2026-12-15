"""Build comparable metrics and a human review worksheet from saved live reports."""

import argparse
import json
import re
from collections import Counter, defaultdict
from math import ceil
from pathlib import Path
from statistics import mean

from run_eval import load_catalog
from rentalmind.privacy import redact_pii


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def cell(value, limit=450):
    value = " ".join(str(redact_pii(str(value))).split())
    value = re.sub(r"<[^>]*>", "", value)
    return (value[:limit] + ("…" if len(value) > limit else "")).replace("|", "\\|")


def verdict(row):
    checks = row["hard_checks"]
    judge = row["judge"]
    hard = "hard PASS" if all(checks.values()) else "hard FAIL"
    semantic = "judge ERROR" if not judge else ("judge PASS" if judge["overall_pass"] else "judge FAIL")
    return f"{hard} / {semantic}"


def judge_timeout(row):
    error = (row.get("judge_error") or "").lower()
    return "timeout" in error or "timed out" in error


def tool_summary(tool):
    output = tool.get("output")
    content = ""
    if isinstance(output, dict):
        hits = output.get("results") or output.get("listings") or output.get("events") or []
        reference = [item.get("chunk_id") or item.get("listing_id") or item.get("event_id")
                     for item in hits[:3] if isinstance(item, dict)]
        content = ", ".join(str(item) for item in reference if item)
        if not content:
            content = ", ".join(str(output[key]) for key in ("status", "knowledge_status", "total_matches", "skill_id")
                                if key in output)
    error = tool.get("error") or {}
    return cell(f"{tool['name']} {tool['status']} {content or error.get('code', '')}", 115)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path("data/eval/reports"))
    parser.add_argument("--baseline", type=Path, required=True)
    args = parser.parse_args()
    directory = args.reports
    old, new, traces = (load(path) for path in
                        (args.baseline, directory / "v4.json", directory / "v4_trace.json"))
    catalog = {case["id"]: case for case in load_catalog()["scenarios"]}
    assert new["mode"] == old["mode"] == "live"
    if set(old["scenarios"]) != set(new["scenarios"]) or set(new["scenarios"]) != set(catalog):
        raise ValueError("Reports must cover the same 20 scenarios")
    if old["catalog_sha256"] != new["catalog_sha256"]:
        raise ValueError("Reports use different golden catalogs")

    rows = []
    regressions = []
    stats = defaultdict(Counter)
    lines = ["# v3 and v4 live evaluation", "", "| Scenario | v3 | v4 #1 | v4 #2 | v4 #3 |",
             "| --- | --- | --- | --- | --- |"]
    review = ["# v4 Judge human review, first run", "",
              "Inputs and answers are excerpts. IDs and output statuses summarize tool evidence.",
              "", "| Scenario | User input | Key tool calls and results | Answer excerpt | Hard checks | Judge score and rationale | Human PASS/FAIL | Disagreement reason |",
              "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for key, case in new["scenarios"].items():
        samples = case["runs"]
        baseline = old["scenarios"][key]["runs"][0]
        assert len(samples) == len(traces[key]) == 3
        lines.append("| " + " | ".join([key, verdict(baseline), *(verdict(r) for r in samples)]) + " |")
        if baseline["passed"] and not samples[0]["passed"]:
            regressions.append(key)
        for row, purpose_trace in zip(samples, traces[key], strict=True):
            rows.append((row, purpose_trace))
            for purpose, usage in row["usage"].items():
                stats[purpose].update({name: usage[name] for name in ("calls", "input_tokens", "output_tokens")})
        r = samples[0]
        turns = r["turns"]
        tools = list(dict.fromkeys(tool_summary(t) for turn in turns for t in turn["tools"]))
        checks = [name for name, passed in r["hard_checks"].items() if not passed]
        dimensions = r["judge"]["dimensions"] if r["judge"] else {}
        scores = "<br>".join(f"{name} {data['score'] if data['score'] is not None else 'N/A'} "
                             f"{cell(data.get('rationale', ''), 140)}" for name, data in dimensions.items())
        if not scores:
            scores = cell((r.get("judge_error") or "No verdict").split(":", 1)[0])
        scenario = catalog[key]
        inputs = [turn.get("user_message", turn.get("input", "")) for turn in scenario["turns"]]
        if not any(inputs):
            inputs = [turn.get("input", turn.get("user", "")) for turn in turns]
        answers = [turn.get("answer") or "(no answer)" for turn in turns]
        fields = [cell(f"{key} {scenario['title']}", 230),
                  "<br>".join(cell(i, 210) for i in inputs),
                  "<br>".join(tools[:10]), "<br>".join(cell(a, 180) for a in answers),
                  cell(", ".join(checks)) if checks else "PASS", scores, "", ""]
        review.append("| " + " | ".join(fields) + " |")

    latencies = sorted(r["active_latency_ms"] for r, _ in rows)
    count = len(rows)
    summary = {
        "samples": count,
        "passed": sum(r["passed"] for r, _ in rows),
        "overall_success_rate": round(sum(r["passed"] for r, _ in rows) / count, 4),
        "pass_at_3": new["pass_at_k"],
        "pass_power_3": new["pass_power_k"],
        "average_active_latency_ms": round(mean(latencies), 2),
        "p95_active_latency_ms": round(latencies[ceil(.95 * count) - 1], 2),
        "judge_errors": sum(bool(r.get("judge_error")) for r, _ in rows),
        "judge_timeouts": sum(judge_timeout(r) for r, _ in rows),
        "agent_transport_error_samples": sum(
            any(any(marker in (t.get("error") or "").lower()
                    for marker in ("deepseek request failed", "ssl", "connection reset"))
                for t in r["turns"]) for r, _ in rows
        ),
        "agent_timeout_samples": sum(any("timeout" in (t.get("error") or "").lower()
                                         or "timed out" in (t.get("error") or "").lower()
                                         or "deadline exceeded" in (t.get("error") or "").lower()
                                         for t in r["turns"]) for r, _ in rows),
        "v3_to_v4_first_regressions": regressions,
        "usage": stats,
    }
    lines.extend(["", f"Overall success: {summary['passed']}/{count} ({summary['overall_success_rate']:.2%}). "
                  f"Pass@3: {summary['pass_at_3']}/20. Pass^3: {summary['pass_power_3']}/20.",
                  f"Active latency mean / P95: {summary['average_active_latency_ms']} / {summary['p95_active_latency_ms']} ms.",
                  f"Judge errors: {summary['judge_errors']}, including {summary['judge_timeouts']} timeouts. "
                  f"Agent transport error samples: {summary['agent_transport_error_samples']}.",
                  "First-run regressions: " + (", ".join(regressions) or "none"), "",
                  "| Purpose | Calls | Input Tokens | Output Tokens |", "| --- | ---: | ---: | ---: |"])
    for purpose, usage in sorted(stats.items()):
        lines.append(f"| {purpose} | {usage['calls']} | {usage['input_tokens']} | {usage['output_tokens']} |")
    (directory / "v4_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf8")
    (directory / "v3_v4_regression.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    (directory / "v4_judge_human_review.md").write_text("\n".join(review) + "\n", encoding="utf8")
    print(json.dumps(summary, ensure_ascii=True))


if __name__ == "__main__":
    main()
