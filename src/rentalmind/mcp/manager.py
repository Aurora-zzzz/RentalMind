"""Lifecycle manager that discovers optional MCP tools at application start."""

from __future__ import annotations

import logging
from collections.abc import Callable

from ..capabilities.registry import CapabilityRegistry
from .adapter import MCPToolAdapter
from .client import MCPClient
from .errors import MCPError
from .models import MCPServerConfig, MCPServerStatus

logger = logging.getLogger(__name__)


class MCPManager:
    def __init__(
        self,
        configs: tuple[MCPServerConfig, ...] = (),
        *,
        client_factory: Callable[[MCPServerConfig], MCPClient] = MCPClient,
    ) -> None:
        self.configs = configs
        self.client_factory = client_factory
        self.clients: dict[str, MCPClient] = {}
        self.statuses: dict[str, MCPServerStatus] = {}
        self.discovered: dict[str, tuple[str, ...]] = {}
        self._initialized = False

    async def initialize(self, registry: CapabilityRegistry, *, reserved_remote=None) -> tuple[MCPServerStatus, ...]:
        if self._initialized:
            return tuple(self.statuses.values())
        for config in self.configs:
            if not config.enabled:
                self.statuses[config.name] = MCPServerStatus(
                    config.name, config.provider, "disabled"
                )
                continue
            client = self.client_factory(config)
            self.clients[config.name] = client
            try:
                descriptors = await client.list_tools()
                adapter = MCPToolAdapter(client, config)
                self.discovered[config.name] = tuple(item.remote_name for item in descriptors)
                for spec in adapter.specs(descriptors):
                    if (config.name, spec.remote_name) != reserved_remote:
                        registry.register(spec)
                self.statuses[config.name] = MCPServerStatus(
                    config.name,
                    config.provider,
                    "ready",
                    discovered_tools=len(descriptors),
                )
                logger.info(
                    "MCP server %s discovered %d tools",
                    config.name,
                    len(descriptors),
                )
            except Exception as exc:  # noqa: BLE001 - optional remote boundary
                self.statuses[config.name] = MCPServerStatus(
                    config.name,
                    config.provider,
                    "unavailable",
                    error=str(exc),
                )
                logger.warning("MCP server %s unavailable: %s", config.name, exc)
                await client.close()
                self.clients.pop(config.name, None)
                self.discovered.pop(config.name, None)
                if config.required:
                    raise MCPError(
                        f"required MCP server {config.name} unavailable: {exc}"
                    ) from exc
        self._initialized = True
        return tuple(self.statuses.values())

    async def close(self) -> None:
        for client in tuple(self.clients.values()):
            await client.close()
        self.clients.clear()
        self.discovered.clear()
        self._initialized = False

    def status(self, name: str) -> MCPServerStatus | None:
        return self.statuses.get(name)


__all__ = ["MCPManager"]
