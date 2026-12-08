"""Application lifecycle and dependency assembly for the HTTP adapter."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from ..app.bootstrap import RuntimeAssembly, build_application, load_environment
from ..context.compaction_models import ContextBudget
from ..context.compactor import RunContextCompactor
from ..context.summarizer import LLMContextSummaryClient
from ..llm.providers.deepseek import DeepSeekAnthropicAdapter
from ..runtime.events import EventLog
from ..runtime.persistence.redis_store import (
    RedisActiveRunStore,
    RedisEventLog,
    RedisIdempotencyStore,
    RedisRunLock,
    RedisSnapshotStore,
)
from ..tasks.store import RedisTaskStore
from ..mcp.manager import MCPManager
from ..mcp.models import MCPServerConfig
from .version import source_build_id


PROJECT_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True, slots=True)
class ApiSettings:
    """Small, environment-backed settings object for the HTTP process."""

    dotenv_path: Path
    memory_mode: str = "remote"
    max_concurrent_runs: int = 4
    event_log_max_runs: int = 1_000
    request_timeout_seconds: float = 35.0
    runtime_persistence: str = "redis"
    runtime_namespace: str = "rentalmind:runtime"
    runtime_lock_ttl_seconds: int = 90
    runtime_retention_seconds: int = 7 * 24 * 3600
    runtime_recover_on_startup: bool = True
    mcp_enabled: bool = False
    mcp_required: bool = False
    mcp_timeout_seconds: float = 10.0
    context_window_tokens: int = 32_768
    context_response_reserve_tokens: int = 4_096
    context_safety_margin_tokens: int = 512
    context_soft_trigger_ratio: float = 0.75
    context_hard_trigger_ratio: float = 0.90
    context_max_recent_messages: int = 12
    context_max_tool_result_chars: int = 6_000
    context_max_compactions_per_run: int = 4
    deepseek_input_cost_per_1k: float = 0.0
    deepseek_output_cost_per_1k: float = 0.0
    build_id: str = "unknown"

    @classmethod
    def from_environment(
        cls,
        values: Mapping[str, str],
        *,
        dotenv_path: Path,
    ) -> "ApiSettings":
        memory_mode = values.get("RENTALMIND_MEMORY_MODE", "remote").lower()
        if memory_mode not in {"none", "remote"}:
            raise ValueError("RENTALMIND_MEMORY_MODE must be 'none' or 'remote'")
        max_concurrent = _positive_int(
            values.get("RENTALMIND_API_MAX_CONCURRENT_RUNS"), 4
        )
        max_event_runs = _positive_int(
            values.get("RENTALMIND_API_EVENT_LOG_MAX_RUNS"), 1_000
        )
        timeout = _positive_float(
            values.get("RENTALMIND_API_REQUEST_TIMEOUT_SECONDS"), 35.0
        )
        runtime_persistence = values.get(
            "RENTALMIND_RUNTIME_PERSISTENCE", "redis"
        ).lower()
        if runtime_persistence not in {"memory", "redis"}:
            raise ValueError("RENTALMIND_RUNTIME_PERSISTENCE must be memory or redis")
        runtime_namespace = values.get(
            "RENTALMIND_RUNTIME_NAMESPACE", "rentalmind:runtime"
        ).strip()
        if not runtime_namespace:
            raise ValueError("RENTALMIND_RUNTIME_NAMESPACE must not be empty")
        runtime_lock_ttl = _positive_int(
            values.get("RENTALMIND_RUNTIME_LOCK_TTL_SECONDS"), 90
        )
        runtime_retention = _positive_int(
            values.get("RENTALMIND_RUNTIME_RETENTION_SECONDS"), 7 * 24 * 3600
        )
        runtime_recover_on_startup = values.get(
            "RENTALMIND_RUNTIME_RECOVER_ON_STARTUP", "true"
        ).lower() in {"1", "true", "yes", "on"}
        mcp_enabled = values.get("RENTALMIND_MCP_ENABLED", "false").lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        mcp_required = values.get("RENTALMIND_MCP_REQUIRED", "false").lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        mcp_timeout = _positive_float(
            values.get("RENTALMIND_MCP_TIMEOUT_SECONDS"), 10.0
        )
        context_window = _positive_int(
            values.get("RENTALMIND_CONTEXT_WINDOW_TOKENS"), 32_768
        )
        context_reserve = _nonnegative_int(
            values.get("RENTALMIND_CONTEXT_RESPONSE_RESERVE_TOKENS"), 4_096
        )
        context_margin = _nonnegative_int(
            values.get("RENTALMIND_CONTEXT_SAFETY_MARGIN_TOKENS"), 512
        )
        context_soft = _ratio(
            values.get("RENTALMIND_CONTEXT_SOFT_TRIGGER_RATIO"), 0.75
        )
        context_hard = _ratio(
            values.get("RENTALMIND_CONTEXT_HARD_TRIGGER_RATIO"), 0.90
        )
        context_recent = _positive_int(
            values.get("RENTALMIND_CONTEXT_MAX_RECENT_MESSAGES"), 12
        )
        context_tool_chars = _positive_int(
            values.get("RENTALMIND_CONTEXT_MAX_TOOL_RESULT_CHARS"), 6_000
        )
        context_compactions = _positive_int(
            values.get("RENTALMIND_CONTEXT_MAX_COMPACTIONS_PER_RUN"), 4
        )
        deepseek_input_cost = _nonnegative_float(
            values.get("RENTALMIND_DEEPSEEK_INPUT_COST_PER_1K"), 0.0
        )
        deepseek_output_cost = _nonnegative_float(
            values.get("RENTALMIND_DEEPSEEK_OUTPUT_COST_PER_1K"), 0.0
        )
        # Keep this derived from the mounted source.  A manually supplied
        # label could hide a stale Uvicorn process from the verifier.
        build_id = source_build_id()
        return cls(
            dotenv_path=dotenv_path,
            memory_mode=memory_mode,
            max_concurrent_runs=max_concurrent,
            event_log_max_runs=max_event_runs,
            request_timeout_seconds=timeout,
            runtime_persistence=runtime_persistence,
            runtime_namespace=runtime_namespace,
            runtime_lock_ttl_seconds=runtime_lock_ttl,
            runtime_retention_seconds=runtime_retention,
            runtime_recover_on_startup=runtime_recover_on_startup,
            mcp_enabled=mcp_enabled,
            mcp_required=mcp_required,
            mcp_timeout_seconds=mcp_timeout,
            context_window_tokens=context_window,
            context_response_reserve_tokens=context_reserve,
            context_safety_margin_tokens=context_margin,
            context_soft_trigger_ratio=context_soft,
            context_hard_trigger_ratio=context_hard,
            context_max_recent_messages=context_recent,
            context_max_tool_result_chars=context_tool_chars,
            context_max_compactions_per_run=context_compactions,
            deepseek_input_cost_per_1k=deepseek_input_cost,
            deepseek_output_cost_per_1k=deepseek_output_cost,
            build_id=build_id,
        )


def resolve_environment(
    *,
    environment: Mapping[str, str] | None = None,
    dotenv_path: str | Path | None = None,
) -> tuple[dict[str, str], Path]:
    path = Path(dotenv_path) if dotenv_path is not None else PROJECT_ROOT / ".env"
    values = load_environment(environment=environment, dotenv_path=path)
    return values, path


def build_runtime_assembly(
    *,
    values: Mapping[str, str],
    settings: ApiSettings,
) -> RuntimeAssembly:
    """Build exactly one Runtime graph for the lifetime of the process."""

    llm = DeepSeekAnthropicAdapter.from_env(env=values)
    context_compactor = RunContextCompactor(
        budget=ContextBudget(
            context_window_tokens=settings.context_window_tokens,
            response_reserve_tokens=settings.context_response_reserve_tokens,
            safety_margin_tokens=settings.context_safety_margin_tokens,
            soft_trigger_ratio=settings.context_soft_trigger_ratio,
            hard_trigger_ratio=settings.context_hard_trigger_ratio,
            max_recent_messages=settings.context_max_recent_messages,
            max_tool_result_chars=settings.context_max_tool_result_chars,
            max_compactions_per_run=settings.context_max_compactions_per_run,
        ),
        summary_client=LLMContextSummaryClient(llm),
    )
    runtime_event_log = EventLog(max_runs=settings.event_log_max_runs)
    runtime_snapshot_store = None
    runtime_active_run_store = None
    runtime_lock = None
    runtime_idempotency_store = None
    runtime_task_store = None
    runtime_redis_client = None
    mcp_manager = None
    if settings.mcp_enabled:
        amap_config = MCPServerConfig.amap_from_environment(
            values,
            timeout_seconds=settings.mcp_timeout_seconds,
            required=settings.mcp_required,
        )
        if amap_config is not None:
            mcp_manager = MCPManager((amap_config,))
    if settings.runtime_persistence == "redis":
        try:
            import redis

            runtime_redis_client = redis.Redis.from_url(
                values.get("REDIS_URL", "redis://localhost:6379/0"),
                decode_responses=True,
            )
            runtime_redis_client.ping()
            runtime_event_log = RedisEventLog(
                runtime_redis_client,
                namespace=settings.runtime_namespace,
                retention_seconds=settings.runtime_retention_seconds,
            )
            runtime_snapshot_store = RedisSnapshotStore(
                runtime_redis_client,
                namespace=settings.runtime_namespace,
                retention_seconds=settings.runtime_retention_seconds,
            )
            runtime_active_run_store = RedisActiveRunStore(
                runtime_redis_client,
                namespace=settings.runtime_namespace,
            )
            runtime_lock = RedisRunLock(
                runtime_redis_client,
                namespace=settings.runtime_namespace,
                ttl_seconds=settings.runtime_lock_ttl_seconds,
            )
            runtime_idempotency_store = RedisIdempotencyStore(
                runtime_redis_client,
                namespace=settings.runtime_namespace,
                retention_seconds=settings.runtime_retention_seconds,
            )
            runtime_task_store = RedisTaskStore(
                runtime_redis_client,
                namespace=settings.runtime_namespace,
            )
        except Exception:
            if runtime_redis_client is not None:
                runtime_redis_client.close()
            raise
    assembly = build_application(
        llm=llm,
        memory_mode=settings.memory_mode,
        environment=values,
        dotenv_path=settings.dotenv_path,
        event_log=runtime_event_log,
        snapshot_store=runtime_snapshot_store,
        active_run_store=runtime_active_run_store,
        run_lock=runtime_lock,
        idempotency_store=runtime_idempotency_store,
        task_store=runtime_task_store,
        mcp_manager=mcp_manager,
        context_compactor=context_compactor,
    )
    assembly.runtime_redis_client = runtime_redis_client
    if settings.runtime_recover_on_startup:
        assembly.runtime.recover_orphaned_runs()
    return assembly


def _positive_int(value: str | None, default: int) -> int:
    if value is None or not value.strip():
        return default
    parsed = int(value)
    if parsed <= 0:
        raise ValueError("integer API settings must be positive")
    return parsed


def _positive_float(value: str | None, default: float) -> float:
    if value is None or not value.strip():
        return default
    parsed = float(value)
    if parsed <= 0:
        raise ValueError("float API settings must be positive")
    return parsed


def _nonnegative_int(value: str | None, default: int) -> int:
    if value is None or not value.strip():
        return default
    parsed = int(value)
    if parsed < 0:
        raise ValueError("integer API settings must not be negative")
    return parsed


def _ratio(value: str | None, default: float) -> float:
    if value is None or not value.strip():
        return default
    parsed = float(value)
    if not 0 < parsed <= 1:
        raise ValueError("context ratios must be in (0, 1]")
    return parsed


def _nonnegative_float(value: str | None, default: float) -> float:
    if value is None or not value.strip():
        return default
    parsed = float(value)
    if parsed < 0:
        raise ValueError("cost settings must not be negative")
    return parsed


__all__ = [
    "ApiSettings",
    "PROJECT_ROOT",
    "build_runtime_assembly",
    "resolve_environment",
]
