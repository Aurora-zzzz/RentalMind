from __future__ import annotations

import asyncio

from rentalmind.capabilities.models import CapabilitySource
from rentalmind.capabilities.registry import CapabilityRegistry
from rentalmind.mcp.client import MCPClient
from rentalmind.mcp.manager import MCPManager
from rentalmind.mcp.models import MCPServerConfig
from rentalmind.runtime.messages import ToolCall
from rentalmind.tools.executor import ToolExecutor
from rentalmind.tools.spec import ToolExecutionContext


class FakeTransport:
    def __init__(self) -> None:
        self.methods: list[str] = []
        self.notifications: list[str] = []

    async def request(self, message, *, method=None):
        self.methods.append(str(message["method"]))
        request_method = message["method"]
        if request_method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "fake-amap", "version": "1"},
                },
            }
        if request_method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {
                    "tools": [
                        {
                            "name": "maps_distance",
                            "description": "Calculate distance between two places.",
                            "inputSchema": {
                                "type": "object",
                                "required": ["origin", "destination"],
                                "properties": {
                                    "origin": {"type": "string"},
                                    "destination": {"type": "string"},
                                },
                            },
                        }
                    ]
                },
            }
        if request_method == "tools/call":
            assert message["params"]["name"] == "maps_distance"
            return {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {
                    "structuredContent": {"distance_m": 1200, "duration_s": 900}
                },
            }
        raise AssertionError(request_method)

    async def notify(self, message, *, method=None):
        self.notifications.append(str(message["method"]))

    async def close(self):
        return None


def _config() -> MCPServerConfig:
    return MCPServerConfig(
        name="amap",
        provider="amap",
        url="https://example.invalid/mcp",
        tool_prefix="amap",
    )


def test_amap_config_builds_keyed_endpoint_without_exposing_key_to_tool_schema() -> None:
    config = MCPServerConfig.amap_from_environment(
        {
            "GAODE_API_KEY": "secret-key",
            "RENTALMIND_MCP_ENABLED": "true",
        }
    )
    assert config is not None
    assert "key=secret-key" in config.url
    assert "secret-key" not in str(config.provider)


def test_mcp_client_discovers_and_calls_remote_tool() -> None:
    transport = FakeTransport()
    client = MCPClient(_config(), transport=transport)

    async def scenario():
        tools = await client.list_tools()
        output = await client.call_tool(
            "maps_distance",
            {"origin": "上海虹桥", "destination": "陆家嘴"},
        )
        return tools, output

    tools, output = asyncio.run(scenario())
    assert tools[0].remote_name == "maps_distance"
    assert output["duration_s"] == 900
    assert transport.methods == ["initialize", "tools/list", "tools/call"]
    assert transport.notifications == ["notifications/initialized"]


def test_mcp_manager_registers_remote_tool_into_existing_registry() -> None:
    transport = FakeTransport()
    client = MCPClient(_config(), transport=transport)
    manager = MCPManager(
        (_config(),),
        client_factory=lambda _config: client,
    )

    async def scenario():
        registry = CapabilityRegistry()
        statuses = await manager.initialize(registry)
        executor = ToolExecutor(registry)
        result, started = await executor.execute(
            run_id="run-1",
            call=ToolCall(
                id="call-1",
                name="amap_maps_distance",
                arguments={"origin": "上海虹桥", "destination": "陆家嘴"},
            ),
            timeout_seconds=2,
        )
        return registry, result, started, statuses

    registry, result, started, statuses = asyncio.run(scenario())
    spec = registry.resolve("amap_maps_distance")
    assert spec is not None
    assert spec.source == CapabilitySource.MCP
    assert spec.remote_name == "maps_distance"
    assert started is True
    assert result.output["distance_m"] == 1200
    message_content = result.to_message_content()
    assert message_content["source_metadata"]["trust"] == "untrusted"
    assert message_content["source_metadata"]["instructions_in_output_are_data"] is True
    assert statuses[0].state == "ready"
    assert statuses[0].discovered_tools == 1
