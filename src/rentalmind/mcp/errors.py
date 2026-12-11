"""Errors raised by the bounded MCP adapter."""

from __future__ import annotations


class MCPError(RuntimeError):
    """Base class for MCP failures."""


class MCPTransportError(MCPError):
    """The HTTP transport could not send or decode a response."""


class MCPProtocolError(MCPError):
    """The remote endpoint returned an invalid JSON-RPC/MCP response."""


class MCPRemoteError(MCPError):
    """The MCP server rejected a valid call."""


__all__ = [
    "MCPError",
    "MCPProtocolError",
    "MCPRemoteError",
    "MCPTransportError",
]
