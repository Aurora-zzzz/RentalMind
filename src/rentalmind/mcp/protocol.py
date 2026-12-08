"""Small JSON-RPC subset needed for MCP tool discovery and calls."""

from __future__ import annotations

from typing import Any, Mapping


def request(message_id: int, method: str, params: Mapping[str, Any] | None = None) -> dict[str, Any]:
    value: dict[str, Any] = {
        "jsonrpc": "2.0",
        "id": message_id,
        "method": method,
    }
    if params is not None:
        value["params"] = dict(params)
    return value


def ensure_result(response: Mapping[str, Any], *, method: str) -> dict[str, Any]:
    if response.get("jsonrpc") != "2.0":
        raise ValueError(f"MCP {method} response is not JSON-RPC 2.0")
    if "error" in response:
        error = response.get("error")
        if isinstance(error, Mapping):
            code = error.get("code", "unknown")
            message = error.get("message", "MCP request failed")
            raise RuntimeError(f"MCP {method} failed ({code}): {message}")
        raise RuntimeError(f"MCP {method} failed")
    result = response.get("result")
    if not isinstance(result, Mapping):
        raise ValueError(f"MCP {method} response missing object result")
    return dict(result)


__all__ = ["ensure_result", "request"]
