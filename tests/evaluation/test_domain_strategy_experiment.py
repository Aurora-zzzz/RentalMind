from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def test_domain_case_manifest_has_frozen_reference_policy() -> None:
    payload = json.loads((ROOT / "data" / "eval" / "strategy" / "p5_domain_cases_v1.json").read_text(encoding="utf-8"))
    assert payload["version"] == "strategy-domain-cases-v1"
    assert len(payload["cases"]) >= 8
    assert all(item["reference_top3"] for item in payload["cases"])


def test_domain_experiment_produces_two_arms() -> None:
    output = ROOT / ".pytest_domain_strategy.json"
    try:
        result = subprocess.run(
            [sys.executable, "scripts/run_domain_strategy_experiment.py", "--output", str(output)],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        payload = json.loads(output.read_text(encoding="utf-8"))
        assert {item["strategy_arm"] for item in payload["summary"]} == {"rent_ascending_baseline", "current_domain_strategy"}
        assert len(payload["rows"]) == 16
    finally:
        output.unlink(missing_ok=True)

