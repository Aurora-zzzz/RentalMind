"""Provider-neutral MCP client for the legacy handshake wire family."""

from __future__ import annotations

import json
from typing import Any, Mapping

from .errors import MCPProtocolError, MCPRemoteError
from .models import MCPServerConfig, MCPToolDescriptor
from .protocol import ensure_result, request
from .transport import MCPTransport, StreamableHTTPTransport


class MCPClient:
    """Discover and invoke remote MCP tools through one bounded client."""

    def __init__(
        self,
        config: MCPServerConfig,
        *,
        transport: MCPTransport | None = None,
    ) -> None:
        self.config = config
        self.transport = transport or StreamableHTTPTransport(
            config.url,
            timeout_seconds=config.timeout_seconds,
            headers=config.headers,
            protocol_version=config.protocol_version,
        )
        self._next_id = 1
        self._initialized = False
        self.server_info: dict[str, Any] = {}

    async def initialize(self) -> dict[str, Any]:
        if self._initialized:
            return dict(self.server_info)
        response = await self.transport.request(
            request(
                self._allocate_id(),
                "initialize",
                {
                    "protocolVersion": self.config.protocol_version,
                    "capabilities": {},
                    "clientInfo": {
                        "name": "rentalmind-agent-py",
                        "version": "0.1.0",
                    },
                },
            ),
            method="initialize",
        )
        try:
            result = ensure_result(response, method="initialize")
        except Exception as exc:  # noqa: BLE001 - normalize protocol details
            raise MCPProtocolError(str(exc)) from exc
        negotiated = result.get("protocolVersion")
        if negotiated and not isinstance(negotiated, str):
            raise MCPProtocolError("MCP initialize protocolVersion must be a string")
        self.server_info = dict(result.get("serverInfo") or {})
        self._initialized = True
        await self.transport.notify(
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            method="notifications/initialized",
        )
        return dict(result)

    async def list_tools(self) -> tuple[MCPToolDescriptor, ...]:
        await self.initialize()
        tools: list[MCPToolDescriptor] = []
        cursor: str | None = None
        for _ in range(20):
            params = {"cursor": cursor} if cursor else {}
            response = await self.transport.request(
                request(self._allocate_id(), "tools/list", params),
                method="tools/list",
            )
            try:
                result = ensure_result(response, method="tools/list")
                raw_tools = result.get("tools", [])
                if not isinstance(raw_tools, list):
                    raise ValueError("tools/list result.tools must be an array")
                tools.extend(MCPToolDescriptor.from_dict(item) for item in raw_tools)
                next_cursor = result.get("nextCursor", result.get("next_cursor"))
                if next_cursor is None:
                    return tuple(tools)
                if not isinstance(next_cursor, str) or not next_cursor.strip():
                    raise ValueError("tools/list nextCursor must be a non-empty string")
                cursor = next_cursor
            except Exception as exc:  # noqa: BLE001 - normalize protocol details
                raise MCPProtocolError(str(exc)) from exc
        raise MCPProtocolError("tools/list pagination exceeded 20 pages")

    async def call_tool(
        self,
        remote_name: str,
        arguments: Mapping[str, Any],
    ) -> Any:
        await self.initialize()
        response = await self.transport.request(
            request(
                self._allocate_id(),
                "tools/call",
                {"name": remote_name, "arguments": dict(arguments)},
            ),
            method="tools/call",
        )
        try:
            result = ensure_result(response, method="tools/call")
        except Exception as exc:  # noqa: BLE001 - normalize remote errors
            raise MCPRemoteError(str(exc)) from exc
        if result.get("isError") is True:
            raise MCPRemoteError(_content_text(result.get("content")))
        if "structuredContent" in result:
            return result["structuredContent"]
        return _normalize_content(result.get("content", []))

    async def close(self) -> None:
        await self.transport.close()
        self._initialized = False

    def _allocate_id(self) -> int:
        value = self._next_id
        self._next_id += 1
        return value


def _normalize_content(content: Any) -> Any:
    if not isinstance(content, list):
        return content
    values: list[Any] = []
    for block in content:
        if not isinstance(block, Mapping):
            values.append(block)
            continue
        if block.get("type") == "text":
            text = str(block.get("text", ""))
            try:
                values.append(json.loads(text))
            except Exception:
                values.append(text)
        else:
            values.append(dict(block))
    if len(values) == 1:
        return values[0]
    return values


def _content_text(content: Any) -> str:
    value = _normalize_content(content)
    if isinstance(value, str):
        return value
    return str(value)


__all__ = ["MCPClient"]
