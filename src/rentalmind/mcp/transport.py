"""Streamable HTTP transport without coupling the Runtime to an SDK."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .errors import MCPTransportError


class MCPTransport(Protocol):
    async def request(self, message: Mapping[str, Any], *, method: str | None = None) -> dict[str, Any]:
        """Send one JSON-RPC request and return one JSON-RPC response."""

    async def notify(self, message: Mapping[str, Any], *, method: str | None = None) -> None:
        """Send a JSON-RPC notification."""

    async def close(self) -> None:
        """Release transport resources."""


class StreamableHTTPTransport:
    """Minimal legacy-era Streamable HTTP transport.

    The AMap endpoint currently uses the handshake-based MCP wire family.
    The transport accepts either a JSON response or an SSE response containing
    JSON-RPC ``data:`` frames, which is the important difference from an
    ordinary JSON HTTP client.
    """

    def __init__(
        self,
        url: str,
        *,
        timeout_seconds: float = 10.0,
        headers: Mapping[str, str] | None = None,
        protocol_version: str = "2025-11-25",
    ) -> None:
        self.url = url
        self.timeout_seconds = timeout_seconds
        self.protocol_version = protocol_version
        self.headers = dict(headers or {})
        self._session_id: str | None = None
        self._closed = False

    async def request(
        self,
        message: Mapping[str, Any],
        *,
        method: str | None = None,
    ) -> dict[str, Any]:
        if self._closed:
            raise MCPTransportError("MCP transport is closed")
        return await asyncio.to_thread(self._request_sync, dict(message), method)

    async def notify(
        self,
        message: Mapping[str, Any],
        *,
        method: str | None = None,
    ) -> None:
        if self._closed:
            raise MCPTransportError("MCP transport is closed")
        await asyncio.to_thread(self._notify_sync, dict(message), method)

    async def close(self) -> None:
        self._closed = True

    def _request_sync(self, message: dict[str, Any], method: str | None) -> dict[str, Any]:
        status, response_headers, body = self._post(message, method=method)
        if status == 202 or not body.strip():
            raise MCPTransportError("MCP request returned no JSON-RPC response")
        return _decode_response(body, response_headers.get("content-type", ""))

    def _notify_sync(self, message: dict[str, Any], method: str | None) -> None:
        self._post(message, method=method)

    def _post(
        self,
        message: dict[str, Any],
        *,
        method: str | None,
    ) -> tuple[int, Mapping[str, str], str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": self.protocol_version,
            **self.headers,
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        # These headers are ignored by legacy servers and help newer gateways
        # route requests when they support the stateless MCP revision.
        if method:
            headers.setdefault("Mcp-Method", method)
        request = Request(
            self.url,
            data=json.dumps(message, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                session_id = response.headers.get("Mcp-Session-Id")
                if session_id:
                    self._session_id = session_id
                body = response.read().decode("utf-8")
                return response.status, dict(response.headers.items()), body
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise MCPTransportError(
                f"MCP HTTP {exc.code}: {detail[:500]}"
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise MCPTransportError(f"MCP transport request failed: {exc}") from exc


def _decode_response(body: str, content_type: str) -> dict[str, Any]:
    if "text/event-stream" not in content_type.lower():
        try:
            value = json.loads(body)
        except json.JSONDecodeError as exc:
            raise MCPTransportError("MCP response is not valid JSON") from exc
        if not isinstance(value, dict):
            raise MCPTransportError("MCP response must be a JSON object")
        return value

    candidates: list[dict[str, Any]] = []
    data_lines: list[str] = []
    for line in body.splitlines() + [""]:
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
            continue
        if line.strip() or not data_lines:
            continue
        payload = "\n".join(data_lines).strip()
        data_lines.clear()
        if not payload or payload == "[DONE]":
            continue
        try:
            value = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            candidates.append(value)
    if not candidates:
        raise MCPTransportError("MCP SSE response contained no JSON-RPC message")
    return candidates[0]


__all__ = ["MCPTransport", "StreamableHTTPTransport"]
