"""Application lifecycle and dependency assembly for the HTTP adapter."""

from __future__ import annotations

from math import isfinite
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Mapping

from ..app.bootstrap import RuntimeAssembly, auxiliary_model_client, build_application, load_environment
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
    request_timeout_seconds: float = 180.0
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
        config = {}
        aliases = {"request_timeout_seconds": "API_REQUEST_TIMEOUT_SECONDS",
                   "max_concurrent_runs": "API_MAX_CONCURRENT_RUNS", "event_log_max_runs": "API_EVENT_LOG_MAX_RUNS"}
        zero_allowed = {"context_response_reserve_tokens", "context_safety_margin_tokens",
                        "deepseek_input_cost_per_1k", "deepseek_output_cost_per_1k"}
        for setting in fields(cls):
            if setting.name in {"dotenv_path", "build_id"}:
                continue
            key = "RENTALMIND_" + aliases.get(setting.name, setting.name.upper())
            raw = values.get(key, "")
            if not raw.strip():
                if key in values and setting.name == "runtime_namespace":
                    raise ValueError(f"Invalid {key}")
                continue
            kind = type(setting.default)
            value = raw.lower() in {"1", "true", "yes", "on"} if kind is bool else kind(raw.strip())
            if kind in (int, float) and (
                not isfinite(value) or value < 0 or value == 0 and setting.name not in zero_allowed
                or setting.name.endswith("_ratio") and value > 1
            ):
                raise ValueError(f"Invalid {key}")
            config[setting.name] = value
        for key, allowed in (("memory_mode", {"local", "remote", "none"}),
                             ("runtime_persistence", {"memory", "redis"})):
            if key in config:
                config[key] = config[key].lower()
                if config[key] not in allowed:
                    raise ValueError(f"Invalid RENTALMIND_{key.upper()}")
        return cls(dotenv_path=dotenv_path, build_id=source_build_id(), **config)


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
    auxiliary_llm = auxiliary_model_client(llm, values)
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
        summary_client=LLMContextSummaryClient(auxiliary_llm),
    )
    runtime_event_log = EventLog(max_runs=settings.event_log_max_runs)
    runtime_snapshot_store = runtime_active_run_store = runtime_lock = None
    runtime_idempotency_store = runtime_redis_client = None
    servers = []
    if settings.mcp_enabled:
        evidence_url = values.get("RENTALMIND_PUBLIC_EVIDENCE_URL", "").strip()
        evidence_server = values.get("RENTALMIND_PUBLIC_EVIDENCE_SERVER", "").strip()
        if evidence_url and evidence_server and values.get("RENTALMIND_PUBLIC_EVIDENCE_TOOL"):
            servers.append(MCPServerConfig(evidence_server, evidence_url, "public_evidence",
                                           timeout_seconds=settings.mcp_timeout_seconds))
        if values.get("GAODE_API_KEY") or values.get("RENTALMIND_AMAP_MCP_URL") or not servers:
            config = MCPServerConfig.amap_from_environment(values, timeout_seconds=settings.mcp_timeout_seconds,
                                                          required=settings.mcp_required)
            if config is not None:
                servers.append(config)
    mcp_manager = MCPManager(tuple(servers)) if servers else None
    if settings.runtime_persistence == "redis":
        namespace = f"{settings.runtime_namespace}:native-v1"
        try:
            import redis

            runtime_redis_client = redis.Redis.from_url(
                values.get("REDIS_URL", "redis://localhost:6379/0"),
                decode_responses=True,
            )
            runtime_redis_client.ping()
            def retained(store):
                return store(runtime_redis_client, namespace=namespace,
                             retention_seconds=settings.runtime_retention_seconds)

            runtime_event_log = retained(RedisEventLog)
            runtime_snapshot_store = retained(RedisSnapshotStore)
            runtime_idempotency_store = retained(RedisIdempotencyStore)
            runtime_active_run_store = RedisActiveRunStore(runtime_redis_client, namespace=namespace)
            runtime_lock = RedisRunLock(runtime_redis_client, namespace=namespace,
                                        ttl_seconds=settings.runtime_lock_ttl_seconds)
        except Exception:
            if runtime_redis_client is not None:
                runtime_redis_client.close()
            raise
    assembly = build_application(
        llm=llm,
        auxiliary_llm=auxiliary_llm,
        memory_mode=settings.memory_mode,
        environment=values,
        dotenv_path=settings.dotenv_path,
        event_log=runtime_event_log,
        snapshot_store=runtime_snapshot_store,
        active_run_store=runtime_active_run_store,
        run_lock=runtime_lock,
        idempotency_store=runtime_idempotency_store,
        mcp_manager=mcp_manager,
        context_compactor=context_compactor,
    )
    assembly.runtime_redis_client = runtime_redis_client
    if settings.runtime_recover_on_startup:
        assembly.runtime.recover_orphaned_runs()
    return assembly
