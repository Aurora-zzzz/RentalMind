"""Validate the frozen strategy-quality contract before model experiments."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from rentalmind.evaluation.legacy import load_agent_scenarios  # noqa: E402
from rentalmind.evaluation.quality_models import QUALITY_DIMENSIONS, ScenarioQualitySpec  # noqa: E402


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(*, rubric_path: Path, matrix_path: Path, holdout_path: Path) -> dict[str, Any]:
    rubric = _load(rubric_path)
    matrix = _load(matrix_path)
    holdout = _load(holdout_path)
    if rubric.get("rubric_version") != "strategy-quality-v1":
        raise ValueError("unexpected rubric version")
    raw_specs = rubric.get("scenarios")
    if not isinstance(raw_specs, list):
        raise ValueError("rubric scenarios must be a list")
    specs = [ScenarioQualitySpec.from_mapping(item) for item in raw_specs]
    spec_ids = [item.scenario_id for item in specs]
    if len(spec_ids) != len(set(spec_ids)):
        raise ValueError("rubric scenario IDs must be unique")

    scenarios = load_agent_scenarios()
    scenario_ids = [item.scenario_id for item in scenarios]
    missing = sorted(set(scenario_ids).difference(spec_ids))
    extra = sorted(set(spec_ids).difference(scenario_ids))
    if missing or extra:
        raise ValueError(f"rubric/catalog mismatch: missing={missing}, extra={extra}")

    invalid_specs: list[str] = []
    for spec in specs:
        if not spec.goal or not spec.subgoals:
            invalid_specs.append(f"{spec.scenario_id}: goal/subgoals missing")
        if not spec.applicable_dimensions and spec.classification != "engineering_only":
            invalid_specs.append(f"{spec.scenario_id}: no quality dimensions")
        if spec.classification != "engineering_only" and not spec.final_answer_requirements:
            invalid_specs.append(f"{spec.scenario_id}: no answer rubric")
        if spec.split not in {"tuning", "regression", "holdout"}:
            invalid_specs.append(f"{spec.scenario_id}: invalid split={spec.split}")
        unknown = sorted(set(spec.applicable_dimensions).difference(QUALITY_DIMENSIONS))
        if unknown:
            invalid_specs.append(f"{spec.scenario_id}: unknown dimensions={unknown}")
    if invalid_specs:
        raise ValueError("; ".join(invalid_specs))

    experiments = matrix.get("experiments")
    expected_experiments = {"P1_planning", "P2_context", "P3_memory", "P4_rag", "P5_domain", "P6_failure"}
    actual_experiments = {
        str(item.get("id")) for item in experiments if isinstance(item, dict)
    } if isinstance(experiments, list) else set()
    if actual_experiments != expected_experiments:
        raise ValueError(f"experiment matrix mismatch: {sorted(actual_experiments)}")
    for item in experiments:
        if not item.get("hypothesis") or len(item.get("arms", ())) < 2 or not item.get("single_factor"):
            raise ValueError(f"experiment is not frozen enough: {item.get('id')}")
        if not item.get("metrics") or int(item.get("repetitions", 0)) < 1:
            raise ValueError(f"experiment metrics/repetitions missing: {item.get('id')}")

    holdout_items = holdout.get("scenarios")
    if not isinstance(holdout_items, list) or len(holdout_items) < 10:
        raise ValueError("holdout must contain at least 10 frozen scenarios")
    holdout_ids = [str(item.get("scenario_id")) for item in holdout_items]
    if any(not item for item in holdout_ids) or len(holdout_ids) != len(set(holdout_ids)):
        raise ValueError("holdout IDs must be non-empty and unique")
    if set(holdout_ids).intersection(scenario_ids):
        raise ValueError("holdout IDs must not overwrite the current catalog")
    for item in holdout_items:
        if not item.get("source_scenario_id") or not item.get("coverage"):
            raise ValueError(f"holdout item is missing provenance: {item.get('scenario_id')}")

    return {
        "rubric_version": rubric["rubric_version"],
        "catalog_scenarios": len(scenarios),
        "rubric_scenarios": len(specs),
        "quality_scenarios": sum(item.classification != "engineering_only" for item in specs),
        "engineering_only_scenarios": sum(item.classification == "engineering_only" for item in specs),
        "holdout_scenarios": len(holdout_items),
        "experiments": sorted(actual_experiments),
        "hashes": {
            "rubric": _sha256(rubric_path),
            "matrix": _sha256(matrix_path),
            "holdout": _sha256(holdout_path),
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rubric",
        type=Path,
        default=PROJECT_ROOT / "data" / "eval" / "strategy_quality_rubric_v1.json",
    )
    parser.add_argument(
        "--matrix",
        type=Path,
        default=PROJECT_ROOT / "data" / "eval" / "strategy_experiment_matrix_v1.json",
    )
    parser.add_argument(
        "--holdout",
        type=Path,
        default=PROJECT_ROOT / "data" / "eval" / "strategy_holdout_v1.json",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = audit(
        rubric_path=args.rubric,
        matrix_path=args.matrix,
        holdout_path=args.holdout,
    )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
