from __future__ import annotations

from pathlib import Path

from rentalmind.evaluation.provenance import build_experiment_provenance, sha256_paths


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_provenance_contains_versions_without_secret_values() -> None:
    rubric = PROJECT_ROOT / "data" / "eval" / "strategy_quality_rubric_v1.json"
    catalog = PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json"
    value = build_experiment_provenance(
        project_root=PROJECT_ROOT,
        provider="deepseek",
        model="test-model",
        strategy_arm="current",
        repetition=1,
        catalog_path=catalog,
        rubric_path=rubric,
        experiment_config={"temperature": 0, "memory_mode": "none"},
    )
    assert value["git_commit"]
    assert value["catalog_sha256"]
    assert value["rubric_sha256"]
    assert value["cost_status"] == "not_configured"
    assert "api_key" not in str(value).lower()


def test_composite_catalog_hash_changes_with_any_catalog_input() -> None:
    legacy = PROJECT_ROOT / "data" / "eval" / "legacy_core_scenarios.json"
    supplemental = PROJECT_ROOT / "data" / "eval" / "agent_scenarios_v1.json"
    value = build_experiment_provenance(
        project_root=PROJECT_ROOT,
        provider="fake",
        model="test-model",
        strategy_arm="current",
        repetition=1,
        catalog_path=supplemental,
        catalog_paths=(legacy, supplemental),
        rubric_path=PROJECT_ROOT / "data" / "eval" / "strategy_quality_rubric_v1.json",
        experiment_config={},
    )
    assert value["catalog_sha256"] == sha256_paths((legacy, supplemental))
    assert value["catalog_sha256"] != sha256_paths((supplemental,))
