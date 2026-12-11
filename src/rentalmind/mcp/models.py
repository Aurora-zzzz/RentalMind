"""Provider-neutral MCP configuration and discovery models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


@dataclass(frozen=True, slots=True)
class MCPServerConfig:
    name: str
    url: str
    provider: str
    enabled: bool = True
    required: bool = False
    timeout_seconds: float = 10.0
    protocol_version: str = "2025-11-25"
    headers: Mapping[str, str] = field(default_factory=dict)
    tool_prefix: str | None = None

    def __post_init__(self) -> None:
        if not self.name.strip() or not self.provider.strip():
            raise ValueError("MCP server name/provider must not be empty")
        if not self.url.startswith(("http://", "https://")):
            raise ValueError("MCP Streamable HTTP URL must be http(s)")
        if self.timeout_seconds <= 0:
            raise ValueError("MCP timeout_seconds must be positive")
        if not self.protocol_version.strip():
            raise ValueError("MCP protocol_version must not be empty")

    @classmethod
    def amap_from_environment(
        cls,
        values: Mapping[str, str],
        *,
        timeout_seconds: float = 10.0,
        required: bool = False,
    ) -> "MCPServerConfig | None":
        key = str(values.get("GAODE_API_KEY", "")).strip()
        explicit_url = str(values.get("RENTALMIND_AMAP_MCP_URL", "")).strip()
        enabled = str(values.get("RENTALMIND_MCP_ENABLED", "false")).lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        if not enabled:
            return None
        if not key and "key=" not in explicit_url:
            raise ValueError("GAODE_API_KEY is required when MCP is enabled")
        url = explicit_url or "https://mcp.amap.com/mcp"
        if key and "key=" not in url:
            url = _append_query(url, {"key": key})
        return cls(
            name="amap-maps-streamableHTTP",
            provider="amap",
            url=url,
            required=required,
            timeout_seconds=timeout_seconds,
            tool_prefix="amap",
        )


@dataclass(frozen=True, slots=True)
class MCPToolDescriptor:
    remote_name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None = None
    annotations: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "MCPToolDescriptor":
        name = str(value.get("name", "")).strip()
        if not name:
            raise ValueError("MCP tools/list item requires name")
        input_schema = value.get("inputSchema", value.get("input_schema", {}))
        if not isinstance(input_schema, Mapping):
            raise ValueError(f"MCP tool {name} inputSchema must be an object")
        output_schema = value.get("outputSchema", value.get("output_schema"))
        if output_schema is not None and not isinstance(output_schema, Mapping):
            raise ValueError(f"MCP tool {name} outputSchema must be an object")
        annotations = value.get("annotations", {})
        return cls(
            remote_name=name,
            description=str(value.get("description", "")),
            input_schema=dict(input_schema),
            output_schema=dict(output_schema) if isinstance(output_schema, Mapping) else None,
            annotations=dict(annotations) if isinstance(annotations, Mapping) else {},
        )


@dataclass(frozen=True, slots=True)
class MCPServerStatus:
    name: str
    provider: str
    state: str
    discovered_tools: int = 0
    error: str | None = None


def _append_query(url: str, params: Mapping[str, str]) -> str:
    split = urlsplit(url)
    query = dict(parse_qsl(split.query, keep_blank_values=True))
    query.update(params)
    return urlunsplit((split.scheme, split.netloc, split.path, urlencode(query), split.fragment))


__all__ = ["MCPServerConfig", "MCPServerStatus", "MCPToolDescriptor"]
