"""FastAPI adapter around the single RentalMind Runtime.

The API owns HTTP concerns only.  Runtime remains the sole owner of model
turns, capability execution, budgets, events and terminal state.
"""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from collections.abc import Callable
from urllib.request import urlopen
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse

from ..runtime.errors import RunNotFoundError, RunResumeConflict, RunResumeError
from ..runtime.state import RunResult
from ..observability.metrics import MetricsAggregator
from ..observability.cost import CostCalculator, Pricing
from ..observability.prometheus import render_prometheus
from ..observability.trace import TraceProjector
from ..tasks.models import TaskState
from .lifecycle import (
    ApiSettings,
    build_runtime_assembly,
    resolve_environment,
)
from .schemas import (
    ChatRequest,
    ChatResponse,
    LiveResponse,
    ReadyResponse,
    RunStatusResponse,
    TaskStatusResponse,
)


logger = logging.getLogger(__name__)


def _idempotency_key(*, user_id: str, session_id: str, request_id: str) -> str:
    """Encode request identity without delimiter-based collisions."""

    return json.dumps(
        [user_id, session_id, request_id],
        ensure_ascii=True,
        separators=(",", ":"),
    )


def create_app(
    *,
    environment: dict[str, str] | None = None,
    dotenv_path: str | None = None,
    assembly_factory: Callable | None = None,
) -> FastAPI:
    values, resolved_dotenv = resolve_environment(
        environment=environment,
        dotenv_path=dotenv_path,
    )
    settings = ApiSettings.from_environment(values, dotenv_path=resolved_dotenv)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        assembly = None
        try:
            assembly = (
                assembly_factory(values, settings)
                if assembly_factory is not None
                else build_runtime_assembly(values=values, settings=settings)
            )
            initialize_mcp = getattr(assembly, "initialize_mcp", None)
            if initialize_mcp is not None:
                await initialize_mcp()
            warm_up = getattr(assembly, "warm_up", None)
            if warm_up is not None:
                await warm_up()
            app.state.assembly = assembly
            app.state.settings = settings
            app.state.run_semaphore = asyncio.Semaphore(settings.max_concurrent_runs)
            yield
        finally:
            if assembly is not None:
                await assembly.close()
            app.state.assembly = None

    app = FastAPI(
        title="RentalMind Agent API",
        version="0.1.0",
        description="HTTP adapter for the single Runtime execution loop.",
        lifespan=lifespan,
    )
    allowed_origins = _allowed_origins(values.get("RENTALMIND_ALLOWED_ORIGINS", ""))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Authorization"],
    )

    @app.get("/health/live", response_model=LiveResponse, tags=["health"])
    async def live() -> LiveResponse:
        return LiveResponse()

    @app.get("/health/ready", response_model=ReadyResponse, tags=["health"])
    async def ready(request: Request) -> ReadyResponse:
        assembly = _assembly_or_503(request)
        redis_status = "ok"
        chroma_status = "ok"
        try:
            if assembly.redis_client is not None:
                await assembly.redis_client.ping()
            if assembly.runtime_redis_client is not None:
                await asyncio.to_thread(assembly.runtime_redis_client.ping)
        except Exception as exc:  # pragma: no cover - depends on live services
            logger.warning("Redis readiness check failed: %s", exc)
            redis_status = "unavailable"

        if assembly.memory_config.chroma_mode == "remote":
            try:
                await asyncio.to_thread(
                    _chroma_heartbeat,
                    assembly.memory_config.chroma_host,
                    assembly.memory_config.chroma_port,
                )
            except Exception as exc:  # pragma: no cover - depends on live service
                logger.warning("Chroma readiness check failed: %s", exc)
                chroma_status = "unavailable"

        if redis_status != "ok" or chroma_status != "ok":
            raise HTTPException(
                status_code=503,
                detail={"redis": redis_status, "chroma": chroma_status},
            )
        mcp_manager = getattr(assembly, "mcp_manager", None)
        mcp_status = "disabled"
        if mcp_manager is not None:
            states = [item.state for item in mcp_manager.statuses.values()]
            if "ready" in states:
                mcp_status = "ok"
            elif "unavailable" in states:
                mcp_status = "unavailable"
            else:
                mcp_status = "starting"
        return ReadyResponse(
            status="ok",
            runtime="ok",
            redis=redis_status,
            chroma=chroma_status,
            memory_mode=assembly.memory_config.chroma_mode,
            mcp=mcp_status,
            build_id=request.app.state.settings.build_id,
        )

    @app.post("/v1/chat", response_model=ChatResponse, tags=["chat"])
    async def chat(payload: ChatRequest, request: Request) -> ChatResponse:
        assembly = _assembly_or_503(request)
        message = payload.message.strip()
        if not message:
            raise HTTPException(status_code=400, detail="message must not be empty")
        session_id = (payload.session_id or str(uuid4())).strip()
        user_id = payload.user_id.strip()
        if not session_id or not user_id:
            raise HTTPException(status_code=400, detail="user_id/session_id must not be empty")
        if payload.run_id and not payload.session_id:
            raise HTTPException(
                status_code=400,
                detail="session_id is required when resuming a run",
            )
        if payload.run_id and payload.task_id:
            raise HTTPException(
                status_code=400,
                detail="run_id and task_id cannot be used together",
            )
        if payload.task_id and not payload.session_id:
            raise HTTPException(
                status_code=400,
                detail="session_id is required when continuing a task",
            )

        semaphore: asyncio.Semaphore = request.app.state.run_semaphore
        async with semaphore:
            try:
                idempotency_key = None
                if payload.request_id:
                    idempotency_key = _idempotency_key(
                        user_id=user_id,
                        session_id=session_id,
                        request_id=payload.request_id,
                    )
                    if assembly.idempotency_store is not None:
                        claim = getattr(assembly.idempotency_store, "claim", None)
                        cached = (
                            claim(idempotency_key)
                            if callable(claim)
                            else assembly.idempotency_store.get(idempotency_key)
                        )
                        if cached is not None:
                            if cached.get("__status") == "pending":
                                raise HTTPException(
                                    status_code=409,
                                    detail={
                                        "code": "request_in_progress",
                                        "message": "request_id is already being processed",
                                    },
                                )
                            return ChatResponse(**cached)
                if payload.run_id is None:
                    active_run = assembly.runtime.active_run_store.get_active_run(
                        user_id=user_id,
                        session_id=session_id,
                    )
                    if active_run is not None:
                        try:
                            active_state = assembly.runtime.inspect(run_id=active_run)
                        except RunNotFoundError:
                            active_state = None
                        if active_state is not None and active_state.status.value == "waiting_user":
                            raise HTTPException(
                                status_code=409,
                                detail={
                                    "code": "active_run_requires_resume",
                                    "run_id": active_run,
                                    "message": "session has a waiting run; provide run_id to resume it",
                                },
                            )
                        # A stale index from a process interruption must not
                        # block a new request forever.
                        assembly.runtime.active_run_store.clear_active_run(
                            user_id=user_id,
                            session_id=session_id,
                            run_id=active_run,
                        )

                operation = (
                    assembly.runtime.resume(
                        run_id=payload.run_id,
                        user_message=message,
                        user_id=user_id,
                        session_id=session_id,
                    )
                    if payload.run_id
                    else assembly.runtime.run(
                        user_message=message,
                        user_id=user_id,
                        session_id=session_id,
                        task_id=payload.task_id,
                    )
                )
                result = await asyncio.wait_for(
                    operation,
                    timeout=request.app.state.settings.request_timeout_seconds,
                )
            except HTTPException:
                raise
            except RunResumeConflict as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except RunNotFoundError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            except RunResumeError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except asyncio.TimeoutError as exc:
                # Runtime normally catches cancellation, records a terminated
                # Run and returns it. This is only a transport-level fallback
                # if finalization itself cannot complete before the deadline.
                raise HTTPException(
                    status_code=504,
                    detail=(
                        "runtime request timed out before a terminal "
                        "RunResult was available"
                    ),
                ) from exc
            except Exception as exc:
                logger.exception("Unhandled Runtime API failure")
                raise HTTPException(status_code=500, detail="runtime request failed") from exc
        response = _to_chat_response(result, session_id=session_id)
        if idempotency_key is not None and assembly.idempotency_store is not None:
            payload_dict = (
                response.model_dump()
                if hasattr(response, "model_dump")
                else response.dict()
            )
            assembly.idempotency_store.put(idempotency_key, payload_dict)
        return response

    @app.get(
        "/v1/runs/{run_id}",
        response_model=RunStatusResponse,
        tags=["runs"],
    )
    async def run_status(
        run_id: str,
        request: Request,
        user_id: str | None = None,
        session_id: str | None = None,
    ) -> RunStatusResponse:
        assembly = _assembly_or_503(request)
        user_id, session_id = _require_resource_identity(request)
        try:
            result = assembly.runtime.inspect(
                run_id=run_id,
                user_id=user_id,
                session_id=session_id,
            )
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RunResumeError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return _to_chat_response(
            result,
            session_id=session_id or _session_for_run(assembly.runtime, run_id),
        )

    @app.get("/v1/runs/{run_id}/trace", tags=["observability"])
    async def run_trace(run_id: str, request: Request) -> dict[str, object]:
        assembly = _assembly_or_503(request)
        user_id, session_id = _require_resource_identity(request)
        try:
            # Trace is a run-owned projection, not a public lookup by opaque
            # ID.  Require the same identity checks as the status endpoint.
            assembly.runtime.inspect(
                run_id=run_id,
                user_id=user_id,
                session_id=session_id,
            )
            events = assembly.runtime.event_log.for_run(run_id)
        except Exception as exc:  # pragma: no cover - storage adapter boundary
            if isinstance(exc, RunResumeError):
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            raise HTTPException(status_code=404, detail="run trace unavailable") from exc
        if not events:
            raise HTTPException(status_code=404, detail="run not found")
        return TraceProjector().project(events).to_dict()

    @app.get("/v1/observability", tags=["observability"])
    async def observability(request: Request) -> dict[str, object]:
        assembly = _assembly_or_503(request)
        aggregator = _metrics_aggregator(request)
        aggregator.observe_event_log(assembly.runtime.event_log)
        return aggregator.snapshot().to_dict()

    @app.get("/metrics", response_class=PlainTextResponse, tags=["observability"])
    async def metrics(request: Request) -> str:
        assembly = _assembly_or_503(request)
        aggregator = _metrics_aggregator(request)
        aggregator.observe_event_log(assembly.runtime.event_log)
        return render_prometheus(aggregator.snapshot())

    @app.get(
        "/v1/tasks/{task_id}",
        response_model=TaskStatusResponse,
        tags=["tasks"],
    )
    async def task_status(
        task_id: str,
        request: Request,
        user_id: str | None = None,
        session_id: str | None = None,
    ) -> TaskStatusResponse:
        assembly = _assembly_or_503(request)
        user_id, session_id = _require_resource_identity(request)
        task_store = assembly.task_store or assembly.runtime.task_store
        task = task_store.load(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="agentic task not found")
        if task.user_id != user_id:
            raise HTTPException(status_code=403, detail="task ownership mismatch")
        if task.session_id != session_id:
            raise HTTPException(status_code=403, detail="task ownership mismatch")
        return _to_task_response(task)

    return app


def _assembly_or_503(request: Request):
    assembly = getattr(request.app.state, "assembly", None)
    if assembly is None:
        raise HTTPException(status_code=503, detail="Runtime is not ready")
    return assembly


def _require_resource_identity(request: Request) -> tuple[str, str]:
    """Require the caller's declared resource scope for read-only endpoints.

    This is an ownership boundary, not authentication: the current MVP still
    accepts ``user_id`` as a client field.  Requiring both fields prevents an
    opaque run/task ID from becoming an unrestricted lookup and makes the
    remaining authentication limitation explicit.
    """

    user_id = str(request.query_params.get("user_id") or "").strip()
    session_id = str(request.query_params.get("session_id") or "").strip()
    if not user_id or not session_id:
        raise HTTPException(
            status_code=400,
            detail="user_id and session_id are required for resource lookup",
        )
    return user_id, session_id


def _metrics_aggregator(request: Request) -> MetricsAggregator:
    settings = request.app.state.settings
    pricing = Pricing(
        input_per_1k=settings.deepseek_input_cost_per_1k,
        output_per_1k=settings.deepseek_output_cost_per_1k,
    )
    calculator = CostCalculator({"deepseek": pricing}) if pricing.input_per_1k or pricing.output_per_1k else None
    return MetricsAggregator(cost_calculator=calculator)


def _to_chat_response(result: RunResult, *, session_id: str) -> ChatResponse:
    return ChatResponse(
        run_id=result.run_id,
        session_id=session_id,
        status=result.status.value,
        answer=result.final_message,
        error=result.error,
        waiting_reason=result.waiting_reason,
        iterations=result.iterations,
        tool_calls=result.tool_calls,
        failed_tool_calls=result.failed_tool_calls,
        last_event_seq=result.last_event_seq,
        task_id=result.task_id,
        task_status=result.task_status,
    )


def _to_task_response(task: TaskState) -> TaskStatusResponse:
    return TaskStatusResponse(
        task_id=task.task_id,
        task_type=task.task_type,
        session_id=task.session_id,
        status=task.status.value,
        goal=task.goal,
        current_constraints=dict(task.current_constraints),
        candidate_refs=list(task.candidate_refs),
        adaptation_count=task.adaptation_count,
        search_round=task.search_round,
        workflow_options=[dict(item) for item in task.workflow_options],
        version=task.version,
    )


def _session_for_run(runtime, run_id: str) -> str:
    state = runtime._restore_state(run_id)  # noqa: SLF001 - API read projection
    return state.session_id


def _chroma_heartbeat(host: str, port: int) -> None:
    with urlopen(f"http://{host}:{port}/api/v1/heartbeat", timeout=3.0) as response:
        if response.status != 200:
            raise RuntimeError(f"Chroma heartbeat returned HTTP {response.status}")


def _allowed_origins(raw: str) -> list[str]:
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    return origins or ["http://localhost:5173"]


app = create_app()


__all__ = ["app", "create_app"]
