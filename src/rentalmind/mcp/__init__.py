"""Optional MCP connectivity for externally hosted capabilities.

The main Runtime does not depend on MCP.  When enabled, discovered remote
tools are adapted into the existing ``ToolSpec``/``ToolExecutor`` pipeline.
"""

from .adapter import MCPToolAdapter
from .client import MCPClient
from .errors import MCPError, MCPProtocolError, MCPTransportError
from .models import MCPServerConfig, MCPToolDescriptor, MCPServerStatus
from .manager import MCPManager
from .transport import MCPTransport, StreamableHTTPTransport

__all__ = [
    "MCPClient",
    "MCPError",
    "MCPManager",
    "MCPProtocolError",
    "MCPServerConfig",
    "MCPServerStatus",
    "MCPToolAdapter",
    "MCPToolDescriptor",
    "MCPTransport",
    "MCPTransportError",
    "StreamableHTTPTransport",
]
