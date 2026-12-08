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
from .registry import ToolRegistry
from .spec import ToolError, ToolExecutionContext, ToolResult, ToolSpec, is_awaitable


@dataclass(frozen=True, slots=True)
class PreparedToolCall:
    call: ToolCall
    spec: ToolSpec
    context: ToolExecutionContext


class ToolExecutor:
    def __init__(
        self,
        registry: ToolRegistry,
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
            # External evidence providers use a structured ``success=false``
            # payload to report an upstream failure. Normalize that boundary
            # to a non-retryable Tool error while preserving the raw payload
            # for the next model turn and evaluation statistics.
            if (
                spec.name == "search_public_evidence"
                and isinstance(value, dict)
                and value.get("success") is False
                and value.get("search_status") in {"failed", "timeout"}
            ):
                return ToolResult(
                    tool_call_id=call.id,
                    tool_name=call.name,
                    status="error",
                    output=value,
                    error=ToolError(
                        code="provider_failure",
                        message=str(value.get("error_type") or "public evidence provider failed"),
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


def validate_arguments(arguments: dict[str, Any], schema: dict[str, Any]) -> str | None:
    required = schema.get("required", [])
    for name in required:
        if name not in arguments:
            return f"missing required argument: {name}"

    properties = schema.get("properties", {})
    if schema.get("additionalProperties") is False:
        unknown = set(arguments) - set(properties)
        if unknown:
            return f"unknown arguments: {sorted(unknown)}"

    for name, value in arguments.items():
        property_schema = properties.get(name)
        if property_schema is None:
            continue
        expected = property_schema.get("type")
        if expected and not _matches_type(value, expected):
            return f"argument {name} must be {expected}"
    return None


def _validation_error_details(
    arguments: dict[str, Any],
    schema: dict[str, Any],
) -> dict[str, Any]:
    """Return bounded, field-level repair guidance for a rejected call."""

    properties = schema.get("properties", {})
    required = [str(item) for item in schema.get("required", [])]
    missing = [name for name in required if name not in arguments]
    unknown = (
        sorted(set(arguments) - set(properties))
        if schema.get("additionalProperties") is False
        else []
    )
    type_errors: dict[str, dict[str, str]] = {}
    for name, value in arguments.items():
        property_schema = properties.get(name)
        if not isinstance(property_schema, dict):
            continue
        expected = property_schema.get("type")
        if expected and not _matches_type(value, expected):
            type_errors[str(name)] = {
                "expected": str(expected),
                "received": type(value).__name__,
            }
    return {
        "missing": missing,
        "unknown": unknown,
        "type_errors": type_errors,
        "allowed_fields": sorted(str(name) for name in properties),
        "repairable": True,
        "repair_limit": 1,
    }


def validate_output(output: Any, schema: dict[str, Any] | None) -> str | None:
    """Validate a handler result at the single Tool boundary.

    The project deliberately implements the small JSON-schema subset needed by
    registered capabilities instead of introducing a second runtime
    dependency.  Validation is intentionally fail-closed for declared fields,
    while schemas that omit a constraint remain compatible with existing tools.
    """

    if not schema:
        return None
    return _validate_value(output, schema, "output")


def _validate_value(value: Any, schema: dict[str, Any], path: str) -> str | None:
    alternatives = schema.get("anyOf") or schema.get("oneOf")
    if alternatives:
        errors = [
            _validate_value(value, alternative, path)
            for alternative in alternatives
            if isinstance(alternative, dict)
        ]
        if any(error is None for error in errors):
            return None
        return f"{path} does not match any declared output schema"

    expected = schema.get("type")
    if expected and not _matches_type(value, expected):
        return f"{path} must be {expected}"

    if "enum" in schema and value not in schema["enum"]:
        return f"{path} must be one of {schema['enum']}"

    if isinstance(value, dict):
        required = schema.get("required", [])
        for name in required:
            if name not in value:
                return f"missing required output field: {path}.{name}"
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            unknown = set(value) - set(properties)
            if unknown:
                return f"unknown output fields at {path}: {sorted(unknown)}"
        for name, property_schema in properties.items():
            if name in value and isinstance(property_schema, dict):
                error = _validate_value(value[name], property_schema, f"{path}.{name}")
                if error is not None:
                    return error

    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            error = _validate_value(item, schema["items"], f"{path}[{index}]")
            if error is not None:
                return error

    return None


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

