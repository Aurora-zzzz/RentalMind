"""Authoritative container acceptance for the long-running Agent service.

Run this from the ``rentalmind-verify`` Compose profile.  It intentionally
uses only the container's Python, current mounted source and RentalMind
network.  A skipped integration result is a hard failure here.
"""

from __future__ import annotations

import json
import os
import sys
import asyncio
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from rentalmind.api.version import source_build_id  # noqa: E402
from rentalmind.evaluation.memory_lifecycle import run_memory_lifecycle  # noqa: E402

from check_memory_integration import smoke as memory_smoke  # noqa: E402
from check_memory_semantic import smoke as semantic_smoke  # noqa: E402


class ContainerVerificationError(RuntimeError):
    pass


def _request(base_url: str, path: str) -> tuple[int, object]:
    url = base_url.rstrip("/") + path
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            body = response.read().decode("utf-8")
            try:
                value: object = json.loads(body)
            except json.JSONDecodeError:
                value = body
            return response.status, value
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise ContainerVerificationError(f"{path} returned HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ContainerVerificationError(f"{path} unavailable: {exc}") from exc


def _check_http_contract() -> None:
    base_url = os.getenv("RENTALMIND_API_BASE_URL", "http://127.0.0.1:18020")
    status, live = _request(base_url, "/health/live")
    if status != 200 or not isinstance(live, dict) or live.get("status") != "ok":
        raise ContainerVerificationError(f"live health failed: {live!r}")

    status, ready = _request(base_url, "/health/ready")
    if status != 200 or not isinstance(ready, dict):
        raise ContainerVerificationError(f"ready health failed: {ready!r}")
    for key in ("runtime", "redis", "chroma"):
        if ready.get(key) != "ok":
            raise ContainerVerificationError(f"ready.{key} is not ok: {ready!r}")
    expected_build = source_build_id()
    if ready.get("build_id") != expected_build:
        raise ContainerVerificationError(
            "stale API process detected: "
            f"running={ready.get('build_id')!r}, mounted_source={expected_build!r}"
        )

    status, openapi = _request(base_url, "/openapi.json")
    if status != 200 or not isinstance(openapi, dict):
        raise ContainerVerificationError("OpenAPI document unavailable")
    paths = set((openapi.get("paths") or {}).keys())
    required = {
        "/health/live",
        "/health/ready",
        "/v1/chat",
        "/v1/runs/{run_id}/trace",
        "/v1/observability",
        "/metrics",
    }
    missing = sorted(required - paths)
    if missing:
        raise ContainerVerificationError(f"OpenAPI missing current routes: {missing}")
    # The endpoint must exist and return exposition text; it must not invoke
    # the paid LLM or create a Run.
    status, metrics = _request(base_url, "/metrics")
    if status != 200 or not isinstance(metrics, str) or "rentalmind_" not in metrics:
        raise ContainerVerificationError("Prometheus endpoint did not return metrics")
    print(f"http_contract=PASS build_id={expected_build}")


def _integration_environment(suffix: str) -> None:
    os.environ["RENTALMIND_CONTAINER_MODE"] = "1"
    os.environ["RENTALMIND_INTEGRATION_NAMESPACE"] = f"rentalmindpy_verify_{suffix}"
    os.environ["RENTALMIND_INTEGRATION_PROFILE_COLLECTION"] = f"rentalmindpy_verify_{suffix}_profile_v2"
    os.environ["RENTALMIND_INTEGRATION_EPISODIC_COLLECTION"] = f"rentalmindpy_verify_{suffix}_episodic_v2"


def _run_memory_checks() -> None:
    suffix = uuid4().hex[:10]
    _integration_environment(suffix)
    asyncio.run(memory_smoke())
    asyncio.run(semantic_smoke())


def _run_s15_remote() -> None:
    suffix = uuid4().hex[:10]
    environment = {
        "MEMORY_NAMESPACE": f"rentalmindpy_verify_s15_{suffix}",
        "CHROMA_MODE": "remote",
        "CHROMA_HOST": os.getenv("CHROMA_HOST", "chromadb"),
        "CHROMA_PORT": os.getenv("CHROMA_PORT", "8000"),
        "CHROMA_PROFILE_COLLECTION": f"rentalmindpy_verify_s15_{suffix}_profile_v2",
        "CHROMA_EPISODIC_COLLECTION": f"rentalmindpy_verify_s15_{suffix}_episodic_v2",
        "CHROMA_KNOWLEDGE_COLLECTION": f"rentalmindpy_verify_s15_{suffix}_knowledge_v1",
        "EMBEDDING_PROVIDER": "hash",
        "EMBEDDING_MODEL": "hash-v1",
        "EMBEDDING_DIMENSION": "64",
        "REDIS_URL": os.getenv("REDIS_URL", "redis://redis:6379/1"),
    }
    result = asyncio.run(
        run_memory_lifecycle(
            mode="remote",
            dotenv_path=str(PROJECT_ROOT / ".env"),
            environment=environment,
        )
    )
    if result.evaluation_status != "completed" or not result.passed:
        raise ContainerVerificationError(
            "S15 remote lifecycle failed: "
            + json.dumps(result.to_dict(), ensure_ascii=False)
        )
    print("s15_remote_memory=PASS")


def main() -> None:
    if os.getenv("RENTALMIND_CONTAINER_MODE") != "1":
        raise ContainerVerificationError(
            "this is the container acceptance command; run it through the Compose verify profile"
        )
    _check_http_contract()
    _run_memory_checks()
    _run_s15_remote()
    print("container_acceptance=PASS")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - CLI must produce one clear failure
        print(f"container_acceptance=FAIL {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
