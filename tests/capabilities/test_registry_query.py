import asyncio

from rentalmind.capabilities.models import (
    CapabilityAvailability,
    CapabilityKind,
    CapabilityQuery,
    CapabilitySpec,
)
from rentalmind.capabilities.registry import CapabilityRegistry
from rentalmind.tools.executor import ToolExecutor
from rentalmind.runtime.messages import ToolCall
from rentalmind.tools.spec import ToolSpec


def _handler(arguments, context):
    return arguments


def test_registry_resolves_versions_and_filters_candidates() -> None:
    registry = CapabilityRegistry()
    registry.register(
        ToolSpec(
            name="search",
            version="1",
            description="Search records",
            tags=("read", "catalog"),
            input_schema={"type": "object"},
            handler=_handler,
            priority=1,
        )
    )
    registry.register(
        ToolSpec(
            name="search",
            version="10",
            description="Search records, newer version",
            tags=("read", "catalog"),
            input_schema={"type": "object"},
            handler=_handler,
            priority=2,
        )
    )
    registry.register(
        CapabilitySpec(
            name="lease_workflow",
            description="Future workflow metadata only",
            kind=CapabilityKind.WORKFLOW,
            tags=("write",),
        )
    )

    assert registry.resolve("search").version == "10"
    candidates = registry.query(
        CapabilityQuery(kind=CapabilityKind.TOOL, tags=("catalog",))
    )
    assert [(candidate.name, candidate.version) for candidate in candidates] == [
        ("search", "10"),
        ("search", "1"),
    ]

    workflow_candidates = registry.query(
        CapabilityQuery(kind=CapabilityKind.WORKFLOW)
    )
    assert [candidate.name for candidate in workflow_candidates] == ["lease_workflow"]
    assert [schema["name"] for schema in registry.model_schemas()] == [
        "search",
        "search",
    ]


def test_registry_surfaces_denial_reason_only_when_requested() -> None:
    registry = CapabilityRegistry()
    registry.register(
        ToolSpec(
            name="external_lookup",
            description="External lookup",
            required_scopes=("external.read",),
            side_effect="external",
            input_schema={"type": "object"},
            handler=_handler,
        )
    )

    query = CapabilityQuery(
        required_scopes=(),
        allow_side_effects=("none",),
    )
    assert registry.query(query) == ()

    candidates = registry.query(
        CapabilityQuery(
            required_scopes=(),
            allow_side_effects=("none",),
            include_unavailable=True,
        )
    )
    assert len(candidates) == 1
    assert candidates[0].availability == CapabilityAvailability.DENIED
    assert candidates[0].denial_reason is not None


def test_metadata_only_capability_cannot_enter_tool_execution_pipeline() -> None:
    registry = CapabilityRegistry()
    registry.register(
        CapabilitySpec(
            name="future_workflow",
            description="Metadata only",
            kind=CapabilityKind.WORKFLOW,
        )
    )

    result, started = asyncio.run(
        ToolExecutor(registry).execute(
            run_id="run-1",
            call=ToolCall(id="call-1", name="future_workflow", arguments={}),
            timeout_seconds=1.0,
        )
    )

    assert started is False
    assert result.status == "rejected"
    assert result.error is not None
    assert result.error.code == "not_executable"


def test_disabled_capability_is_visible_as_unavailable_only_when_requested() -> None:
    registry = CapabilityRegistry()
    registry.register(
        ToolSpec(
            name="disabled_tool",
            description="Disabled test capability",
            input_schema={"type": "object"},
            handler=_handler,
            enabled=False,
        )
    )

    assert registry.query(CapabilityQuery()) == ()
    candidates = registry.query(CapabilityQuery(include_unavailable=True))
    assert len(candidates) == 1
    assert candidates[0].availability == CapabilityAvailability.UNAVAILABLE
    assert candidates[0].denial_reason == "capability is disabled"


def test_tool_spec_rejects_non_callable_handler() -> None:
    try:
        ToolSpec(
            name="invalid_handler",
            description="Invalid test capability",
            input_schema={"type": "object"},
            handler=42,
        )
    except ValueError as exc:
        assert str(exc) == "ToolSpec handler must be callable"
    else:
        raise AssertionError("non-callable handler should be rejected")
