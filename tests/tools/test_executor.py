from __future__ import annotations

import asyncio

from rentalmind.runtime.messages import ToolCall
from rentalmind.tools.executor import ToolExecutor
from rentalmind.capabilities.registry import CapabilityRegistry
from rentalmind.tools.spec import ToolSpec


def test_tool_output_schema_is_validated_before_reaching_runtime() -> None:
    registry = CapabilityRegistry()

    def malformed(arguments, context):
        return {"ok": "yes"}

    registry.register(
        ToolSpec(
            name="malformed",
            description="test output validation",
            input_schema={"type": "object"},
            output_schema={
                "type": "object",
                "required": ["ok"],
                "properties": {"ok": {"type": "boolean"}},
            },
            handler=malformed,
        )
    )

    result, started = asyncio.run(
        ToolExecutor(registry).execute(
            run_id="run-1",
            call=ToolCall(id="call-1", name="malformed", arguments={}),
            timeout_seconds=1.0,
        )
    )

    assert started is True
    assert result.status == "error"
    assert result.output is None
    assert result.error is not None
    assert result.error.code == "invalid_output"


def test_tool_output_schema_allows_declared_optional_fields() -> None:
    registry = CapabilityRegistry()
    registry.register(
        ToolSpec(
            name="valid",
            description="test output validation",
            input_schema={"type": "object"},
            output_schema={
                "type": "object",
                "required": ["items"],
                "properties": {
                    "items": {"type": "array", "items": {"type": "string"}},
                    "next": {"type": "string"},
                },
            },
            handler=lambda arguments, context: {"items": ["A", "B"]},
        )
    )

    result, _ = asyncio.run(
        ToolExecutor(registry).execute(
            run_id="run-1",
            call=ToolCall(id="call-1", name="valid", arguments={}),
            timeout_seconds=1.0,
        )
    )

    assert result.status == "success"
    assert result.output == {"items": ["A", "B"]}


def test_tool_executor_rejects_output_over_maximum_bytes() -> None:
    async def handler(arguments, context):
        del arguments, context
        return {"payload": "x" * 128}

    registry = CapabilityRegistry()
    registry.register(
        ToolSpec(
            name="large",
            version="1",
            description="large output fixture",
            input_schema={"type": "object"},
            output_schema={"type": "object"},
            handler=handler,
            max_output_bytes=32,
        )
    )
    executor = ToolExecutor(registry)

    result, started = asyncio.run(
        executor.execute(
            run_id="run-large",
            call=ToolCall(id="call-large", name="large", arguments={}),
            timeout_seconds=1,
        )
    )

    assert started is True
    assert result.status == "error"
    assert result.error is not None
    assert result.error.code == "output_too_large"
    assert result.error.details == {"output_bytes": 143, "max_output_bytes": 32}


def test_domain_failure_payload_is_passed_through_without_name_based_handling() -> None:
    registry = CapabilityRegistry()
    registry.register(
        ToolSpec(
            name="search_public_evidence",
            description="evidence",
            input_schema={"type": "object"},
            output_schema={"type": "object", "required": ["success", "search_status"]},
            handler=lambda arguments, context: {
                "success": False,
                "search_status": "timeout",
                "error_type": "upstream_timeout",
                "results": [],
            },
        )
    )
    result, started = asyncio.run(
        ToolExecutor(registry).execute(
            run_id="run-evidence",
            call=ToolCall(id="call-evidence", name="search_public_evidence", arguments={}),
            timeout_seconds=1.0,
        )
    )
    assert started is True
    assert result.status == "success"
    assert result.output["search_status"] == "timeout"
    assert result.output["success"] is False
    assert result.error is None


def test_declared_enum_is_validated_before_tool_execution():
    registry = CapabilityRegistry()
    registry.register(ToolSpec(
        name="select", description="Select an option",
        input_schema={"properties": {"choice": {"type": "string", "enum": ["one", "two"]}}},
        handler=lambda *_: "executed",
    ))
    result, started = asyncio.run(ToolExecutor(registry).execute(
        run_id="id", call=ToolCall("call", "select", {"choice": "other"}), timeout_seconds=1,
    ))
    assert not started
    assert result.error.code == "invalid_arguments"


def test_range_and_size_validation_rejects_before_tool_execution():
    from rentalmind.capabilities.registry import CapabilityRegistry
    from rentalmind.runtime.messages import ToolCall
    from rentalmind.tools.executor import ToolExecutor
    from rentalmind.tools.spec import ToolSpec

    def handler(*args):
        raise AssertionError("invalid request reached handler")

    registry = CapabilityRegistry()
    registry.register(ToolSpec(name="range_check", description="range check", handler=handler,
        input_schema={"type": "object", "properties": {
            "number": {"type": "integer", "minimum": 1, "maximum": 9},
            "text": {"type": "string", "minLength": 1, "maxLength": 3},
            "items": {"type": "array", "minItems": 1, "maxItems": 2},
        }}))
    executor = ToolExecutor(registry)

    async def run():
        for key, value in (("number", 0), ("number", 10), ("text", ""), ("text", "long"),
                           ("items", []), ("items", [1, 2, 3])):
            prepared, rejection = await executor.prepare(run_id="run",
                call=ToolCall("test", "range_check", {key: value}))
            assert prepared is None
            assert rejection.status == "rejected"
            assert rejection.error.code == "invalid_arguments"
            assert rejection.error.details["repairable"] is True

    asyncio.run(run())
