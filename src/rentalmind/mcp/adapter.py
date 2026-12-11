"""Adapt discovered MCP tools into the existing local ToolSpec contract."""

from __future__ import annotations

from typing import Any

from ..capabilities.models import CapabilitySource
from ..tools.spec import ToolExecutionContext, ToolSpec
from .client import MCPClient
from .models import MCPServerConfig, MCPToolDescriptor


class MCPToolAdapter:
    def __init__(self, client: MCPClient, config: MCPServerConfig) -> None:
        self.client = client
        self.config = config

    def specs(self, descriptors: tuple[MCPToolDescriptor, ...]) -> tuple[ToolSpec, ...]:
        return tuple(self._spec(descriptor) for descriptor in descriptors)

    def public_name(self, remote_name: str) -> str:
        prefix = self.config.tool_prefix or self.config.provider
        return f"{prefix}_{remote_name}"

    def _spec(self, descriptor: MCPToolDescriptor) -> ToolSpec:
        public_name = self.public_name(descriptor.remote_name)

        async def handler(
            arguments: dict[str, Any],
            context: ToolExecutionContext,
        ) -> Any:
            del context
            return await self.client.call_tool(descriptor.remote_name, arguments)

        return ToolSpec(
            name=public_name,
            version="mcp-1",
            description=(
                descriptor.description
                or f"Remote MCP tool {descriptor.remote_name} from {self.config.provider}."
            ),
            input_schema=descriptor.input_schema,
            output_schema=descriptor.output_schema,
            tags=("mcp", self.config.provider, "remote"),
            side_effect="external",
            timeout_seconds=self.config.timeout_seconds,
            source=CapabilitySource.MCP,
            provider=self.config.provider,
            remote_name=descriptor.remote_name,
            handler=handler,
        )


__all__ = ["MCPToolAdapter"]
