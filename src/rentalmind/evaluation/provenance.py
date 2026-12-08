"""Experiment provenance helpers with secret-safe Git/config fingerprints."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any, Mapping


def sha256_file(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sha256_paths(paths: list[str | Path] | tuple[str | Path, ...]) -> str:
    """Fingerprint an ordered set of source files without exposing contents."""

    return sha256_json(
        [
            {"path": str(Path(path)), "sha256": sha256_file(path)}
            for path in paths
        ]
    )


def sha256_json(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def git_provenance(project_root: str | Path) -> dict[str, Any]:
    root = Path(project_root)

    def run(*args: str) -> str | None:
        try:
            value = subprocess.check_output(
                ["git", "-C", str(root), *args],
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
        except (OSError, subprocess.CalledProcessError):
            return None
        return value or None

    return {
        "git_commit": run("rev-parse", "HEAD"),
        "git_branch": run("branch", "--show-current"),
        "git_dirty": bool(run("status", "--porcelain")),
    }


def build_experiment_provenance(
    *,
    project_root: str | Path,
    provider: str,
    model: str,
    strategy_arm: str,
    repetition: int,
    catalog_path: str | Path,
    catalog_paths: list[str | Path] | tuple[str | Path, ...] | None = None,
    rubric_path: str | Path,
    experiment_config: Mapping[str, Any],
) -> dict[str, Any]:
    resolved_catalog_paths = tuple(catalog_paths) if catalog_paths else (catalog_path,)
    return {
        **git_provenance(project_root),
        "provider": provider,
        "model": model,
        "strategy_arm": strategy_arm,
        "repetition": repetition,
        "catalog_path": str(catalog_path),
        "catalog_paths": [str(path) for path in resolved_catalog_paths],
        "catalog_sha256": sha256_paths(resolved_catalog_paths),
        "rubric_path": str(rubric_path),
        "rubric_sha256": sha256_file(rubric_path),
        "experiment_config_sha256": sha256_json(experiment_config),
        "cost_status": "not_configured",
    }


__all__ = [
    "build_experiment_provenance",
    "git_provenance",
    "sha256_file",
    "sha256_json",
    "sha256_paths",
]
