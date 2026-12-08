"""Optional real MCP discovery smoke test.

Run only when a local ``GAODE_API_KEY`` is configured and outbound access is
available.  The script never prints the configured URL or query-string key.
"""

from __future__ import annotations

import asyncio
import sys

from rentalmind.app.bootstrap import load_environment
from rentalmind.mcp.client import MCPClient
from rentalmind.mcp.models import MCPServerConfig


async def main() -> int:
    values = load_environment()
    values = {**values, "RENTALMIND_MCP_ENABLED": "true"}
    config = MCPServerConfig.amap_from_environment(values)
    if config is None:
        print("mcp=disabled")
        return 2
    client = MCPClient(config)
    try:
        tools = await client.list_tools()
        print(f"mcp=ok provider={config.provider} tools={len(tools)}")
        for item in tools:
            print(f"tool={item.remote_name}")
        return 0
    except Exception as exc:  # noqa: BLE001 - smoke-test boundary
        print(f"mcp=error type={type(exc).__name__} message={exc}")
        return 1
    finally:
        await client.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
