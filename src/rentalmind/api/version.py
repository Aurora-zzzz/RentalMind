"""Build identity used to detect a stale long-running API process."""

from __future__ import annotations

import hashlib
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]
SOURCE_ROOT = PROJECT_ROOT / "src" / "rentalmind"


def source_build_id() -> str:
    """Return a deterministic identity for the mounted Python source tree.

    Docker mounts the workspace into the reusable base image.  Uvicorn does
    not reload already-imported modules after a file changes, so the running
    process and the mounted source can otherwise silently diverge.  The
    verifier compares this value with the value calculated at API startup.
    """

    digest = hashlib.sha256()
    for path in sorted(SOURCE_ROOT.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        digest.update(path.relative_to(PROJECT_ROOT).as_posix().encode("utf-8"))
        digest.update(path.read_bytes())
    return f"source-{digest.hexdigest()[:16]}"


__all__ = ["PROJECT_ROOT", "SOURCE_ROOT", "source_build_id"]
