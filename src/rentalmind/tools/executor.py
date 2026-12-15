"""Unified validation, policy and execution pipeline for Tools."""

from __future__ import annotations

import asyncio
import inspect
import json
import time
from dataclasses import dataclass
from typing import Any

from ..capabilities.models import CapabilityKind, CapabilitySource
from ..runtime.messages import ToolCall
from ..runtime.policy import AllowAllPolicy, ToolPolicy
from ..capabilities.registry import CapabilityRegistry
from .spec import ToolError, ToolExecutionContext, ToolResult, ToolSpec, is_awaitable


@dataclass(frozen=True, slots=True)
class PreparedToolCall:
    call: ToolCall
    spec: ToolSpec
    context: ToolExecutionContext


class ToolExecutor:
    def __init__(
        self,
        registry: CapabilityRegistry,
        *,
        policy: ToolPolicy | None = None,
    ) -> None:
        self.registry = registry
        self.policy = policy or AllowAllPolicy()

    async def prepare(
        self,
        *,
        run_id: str,
        call: ToolCall,
        user_id: str = "anonymous",
        session_id: str = "default",
    ) -> tuple[PreparedToolCall | None, ToolResult | None]:
        spec = self.registry.resolve(call.name)
        if spec is None:
            return None, self._rejected(call, "not_found", "tool is not registered")
        if spec.kind != CapabilityKind.TOOL or getattr(spec, "handler", None) is None:
            return None, self._rejected(
                call,
                "not_executable",
                "registered capability is not executable as a Tool",
            )

        validation_error = validate_arguments(call.arguments, spec.input_schema)
        if validation_error is not None:
            return None, self._rejected(
                call,
                "invalid_arguments",
                validation_error,
                details=_validation_error_details(
                    call.arguments,
                    spec.input_schema,
                ),
            )

        decision = await self.policy.check(spec=spec, call=call, run_id=run_id)
        if not decision.allowed:
            return None, self._rejected(
                call,
                "unauthorized",
                decision.reason or "tool call rejected by policy",
            )

        return (
            PreparedToolCall(
                call=call,
                spec=spec,
                context=ToolExecutionContext(
                    run_id=run_id,
                    tool_call_id=call.id,
                    user_id=user_id,
                    session_id=session_id,
                ),
            ),
            None,
        )

    async def execute_prepared(
        self,
        prepared: PreparedToolCall,
        *,
        timeout_seconds: float,
    ) -> ToolResult:
        call = prepared.call
        spec = prepared.spec
        started_at = time.perf_counter()
        try:
            if inspect.iscoroutinefunction(spec.handler):
                value = await asyncio.wait_for(
                    spec.handler(call.arguments, prepared.context),
                    timeout=timeout_seconds,
                )
            else:
                value = await asyncio.wait_for(
                    asyncio.to_thread(
                        spec.handler,
                        call.arguments,
                        prepared.context,
                    ),
                    timeout=timeout_seconds,
                )
                if is_awaitable(value):
                    value = await asyncio.wait_for(value, timeout=timeout_seconds)
            duration_ms = int((time.perf_counter() - started_at) * 1000)
            try:
                output_size = len(
                    json.dumps(value, ensure_ascii=False, default=str).encode("utf-8")
                )
            except (TypeError, ValueError, OverflowError) as exc:
                return ToolResult(
                    tool_call_id=call.id,
                    tool_name=call.name,
                    status="error",
                    error=ToolError(
                        code="invalid_output",
                        message=f"tool output is not JSON serializable: {exc}",
                        retryable=False,
                    ),
                    duration_ms=duration_ms,
                    untrusted_source=spec.source is CapabilitySource.MCP,
                )
            if output_size > spec.max_output_bytes:
                return ToolResult(
                    tool_call_id=call.id,
                    tool_name=call.name,
                    status="error",
                    error=ToolError(
                        code="output_too_large",
                        message="tool output exceeds the configured byte limit",
                        retryable=False,
                        details={
                            "output_bytes": output_size,
                            "max_output_bytes": spec.max_output_bytes,
                        },
                    ),
                    duration_ms=duration_ms,
                    untrusted_source=spec.source is CapabilitySource.MCP,
                )
            output_error = validate_output(value, spec.output_schema)
            if output_error is not None:
                return ToolResult(
                    tool_call_id=call.id,
                    tool_name=call.name,
                    status="error",
                    error=ToolError(
                        code="invalid_output",
                        message=output_error,
                        retryable=False,
                    ),
                    duration_ms=duration_ms,
                    untrusted_source=spec.source is CapabilitySource.MCP,
                )
            return ToolResult(
                tool_call_id=call.id,
                tool_name=call.name,
                status="success",
                output=value,
                duration_ms=duration_ms,
                untrusted_source=spec.source is CapabilitySource.MCP,
            )
        except asyncio.TimeoutError:
            duration_ms = int((time.perf_counter() - started_at) * 1000)
            return ToolResult(
                tool_call_id=call.id,
                tool_name=call.name,
                status="error",
                error=ToolError(
                    code="timeout",
                    message="tool execution timed out",
                    retryable=True,
                ),
                duration_ms=duration_ms,
                untrusted_source=spec.source is CapabilitySource.MCP,
            )
        except Exception as exc:  # noqa: BLE001 - normalize tool failures
            duration_ms = int((time.perf_counter() - started_at) * 1000)
            return ToolResult(
                tool_call_id=call.id,
                tool_name=call.name,
                status="error",
                error=ToolError(
                    code="permanent",
                    message=str(exc),
                    retryable=False,
                ),
                duration_ms=duration_ms,
                untrusted_source=spec.source is CapabilitySource.MCP,
            )

    async def execute(
        self,
        *,
        run_id: str,
        call: ToolCall,
        timeout_seconds: float,
        user_id: str = "anonymous",
        session_id: str = "default",
    ) -> tuple[ToolResult, bool]:
        """Return `(result, started)`; started is false for pre-execution rejection."""

        prepared, rejection = await self.prepare(
            run_id=run_id,
            call=call,
            user_id=user_id,
            session_id=session_id,
        )
        if rejection is not None:
            return rejection, False
        assert prepared is not None
        return await self.execute_prepared(prepared, timeout_seconds=timeout_seconds), True

    @staticmethod
    def _rejected(
        call: ToolCall,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> ToolResult:
        return ToolResult(
            tool_call_id=call.id,
            tool_name=call.name,
            status="rejected",
            error=ToolError(
                code=code,
                message=message,
                retryable=False,
                details=details,
            ),
        )


def _schema_issues(value, schema, path=""):
    alternatives = schema.get("anyOf") or schema.get("oneOf")
    if alternatives:
        matches = sum(not list(_schema_issues(value, option, path)) for option in alternatives)
        if not matches or "oneOf" in schema and matches != 1:
            yield path, "schema", "does not match declared alternatives"
            return
    expected = schema.get("type")
    if expected and not _matches_type(value, expected):
        yield path, "type", {"expected": expected, "received": type(value).__name__}
        return
    if "enum" in schema and value not in schema["enum"]:
        yield path, "enum", f"must be one of {schema['enum']}"
    if isinstance(value, str):
        size, bounds = len(value), ("minLength", "maxLength")
    elif isinstance(value, list):
        size, bounds = len(value), ("minItems", "maxItems")
    elif type(value) in (int, float):
        size, bounds = value, ("minimum", "maximum")
    else:
        bounds = None
    if bounds:
        minimum, maximum = bounds
        if minimum in schema and not size >= schema[minimum]:
            yield path, "range", f"must satisfy {minimum}={schema[minimum]}"
        if maximum in schema and not size <= schema[maximum]:
            yield path, "range", f"must satisfy {maximum}={schema[maximum]}"
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        def field(name):
            return f"{path}.{name}" if path else name
        for name in schema.get("required", ()):
            if name not in value:
                yield field(name), "missing", "is required"
        for name in sorted(value):
            if name in properties:
                yield from _schema_issues(value[name], properties[name], field(name))
            elif schema.get("additionalProperties") is False:
                yield field(name), "unknown", "is not an allowed field"
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            yield from _schema_issues(item, schema["items"], f"{path}[{index}]")


def _message(issue, label):
    field, kind, detail = issue
    if kind == "missing":
        return f"missing required {label}: {field}"
    if kind == "type":
        detail = "must be " + detail["expected"]
    return f"{label} {field} {detail}"


def validate_arguments(arguments: dict[str, Any], schema: dict[str, Any]) -> str | None:
    issue = next(_schema_issues(arguments, schema), None)
    return _message(issue, "argument") if issue else None


def _validation_error_details(arguments, schema):
    issues = list(_schema_issues(arguments, schema))
    return {
        "missing": [field for field, kind, _ in issues if kind == "missing"],
        "unknown": [field for field, kind, _ in issues if kind == "unknown"],
        "type_errors": {field: info for field, kind, info in issues if kind == "type"},
        "allowed_fields": sorted(schema.get("properties", {})),
        "repairable": True,
        "repair_limit": 1,
    }


def validate_output(output: Any, schema: dict[str, Any] | None) -> str | None:
    issue = next(_schema_issues(output, schema or {}), None)
    return _message(issue, "output field") if issue else None


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    return True

