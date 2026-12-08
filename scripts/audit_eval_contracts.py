"""Audit the resolved 30-scenario execution contracts.

The historical catalogs intentionally remain unchanged.  This command
materializes the contract each loader resolves for every scenario, including
legacy exact trajectories and the newer required/optional tool fields, so a
reviewer can distinguish a missing contract from a deliberately exact legacy
one.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from rentalmind.evaluation.legacy import load_agent_scenarios  # noqa: E402


def build_audit() -> dict[str, object]:
    scenarios = load_agent_scenarios()
    rows: list[dict[str, object]] = []
    for scenario in scenarios:
        contract = scenario.to_dict()["execution_contract"]
        assert isinstance(contract, dict)
        # Keep the resolved values as authored by the loader.  An omitted
        # limit is a contract defect, not an implicit evaluator default.
        contract = dict(contract)
        rows.append(
            {
                "scenario_id": scenario.scenario_id,
                "name": scenario.name,
                "category": scenario.metadata.get("category"),
                "tags": scenario.metadata.get("tags", []),
                "turn_count": len(scenario.turns),
                "contract_enforcement": (
                    "legacy_exact_sequence"
                    if scenario.contract_source == "legacy_exact"
                    else "flexible_capability_contract"
                ),
                "contract": contract,
                "failure_reason": scenario.failure_reason,
                "fault_injection_declared": bool(scenario.fault_injection),
            }
        )
    ids = [str(item["scenario_id"]) for item in rows]
    duplicate_ids = sorted({item for item in ids if ids.count(item) > 1})
    return {
        "schema_version": "evaluation-contracts-v1",
        "catalog": "legacy_core_scenarios.json + agent_scenarios_v1.json",
        "total": len(rows),
        "unique_ids": len(ids) == len(set(ids)),
        "duplicate_ids": duplicate_ids,
        "runtime_defaults": {
            "max_attempts": 8,
            "max_redundant_calls": 1,
            "expected_terminal_state": "completed",
        },
        "scenarios": rows,
    }


def render_markdown(payload: dict[str, object]) -> str:
    lines = [
        "# Evaluation Contract Audit",
        "",
        f"- schema: `{payload['schema_version']}`",
        f"- catalog: `{payload['catalog']}`",
        f"- total: `{payload['total']}`",
        f"- unique IDs: `{payload['unique_ids']}`",
        "",
        "`legacy_exact_sequence` preserves the historical exact trajectory; "
        "`flexible_capability_contract` uses required/optional/forbidden tools "
        "and ordering constraints.",
        "",
        "| Scenario | Enforcement | Required | Optional | Forbidden | Order | Fault injection |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in payload["scenarios"]:
        contract = row["contract"]
        order = ", ".join(
            f"{item['before']}→{item['after']}"
            for item in contract["ordering_constraints"]
        ) or "-"
        lines.append(
            "| `{id}` | `{mode}` | `{required}` | `{optional}` | `{forbidden}` | "
            "`{order}` | `{fault}` |".format(
                id=row["scenario_id"],
                mode=row["contract_enforcement"],
                required=", ".join(contract["required_tools"]) or "-",
                optional=", ".join(contract["allowed_optional_tools"]) or "-",
                forbidden=", ".join(contract["forbidden_tools"]) or "-",
                order=order,
                fault="declared" if row["fault_injection_declared"] else "not declared",
            )
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "data" / "eval" / "scenario_contract_audit.json",
    )
    args = parser.parse_args()
    payload = build_audit()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    args.output.with_suffix(".md").write_text(render_markdown(payload), encoding="utf-8")
    print(
        json.dumps(
            {
                "total": payload["total"],
                "unique_ids": payload["unique_ids"],
                "output": str(args.output),
            },
            ensure_ascii=False,
        )
    )
    return 0 if payload["total"] == 30 and payload["unique_ids"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
