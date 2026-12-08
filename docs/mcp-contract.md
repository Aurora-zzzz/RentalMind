# MCP Capability Contract

**状态：已接入第一版可选 MCP Streamable HTTP Client 与高德工具发现适配。**

MCP 是外部能力的通信协议，不是新的 Agent Loop，也不是第四种业务能力。远程 MCP 工具仍然以 `kind=tool` 进入现有 Capability Registry，只额外标记 `source=mcp`、`provider` 和 `remote_name`。

## 1. 当前闭环

```text
应用启动
  -> MCPManager
  -> MCPClient.initialize()
  -> MCPClient.list_tools()
  -> MCPToolAdapter 转换为 ToolSpec
  -> Capability Registry
  -> Runtime/ToolExecutor
  -> MCPClient.call_tool()
  -> ToolResult
  -> 模型下一轮
```

MCP Server 不可以直接修改 RunState、TaskState 或 Event Log。所有远程结果仍然由 Runtime 的 Tool 管线校验、记录和回写。

## 2. 高德配置

启用时使用：

```text
GAODE_API_KEY=<本地密钥>
RENTALMIND_MCP_ENABLED=true
```

默认端点为 `https://mcp.amap.com/mcp`，启动时由 Client 将 Key 作为查询参数加入。也可以通过 `RENTALMIND_AMAP_MCP_URL` 提供完整地址。密钥不得进入模型上下文、Tool Schema、日志或版本库。

MCP 默认是可选外部依赖：发现失败时本地 Tool 仍然可用，服务器状态记为 `unavailable`。只有 `RENTALMIND_MCP_REQUIRED=true` 时，发现失败才会阻止应用启动。

## 3. Schema 和命名

远程 `tools/list` 的 `inputSchema` 映射为内部 `ToolSpec.input_schema`，`outputSchema` 映射为 `output_schema`。为避免与本地工具重名，公开名称默认使用：

```text
<provider>_<remote_name>
```

例如高德远程工具 `maps_distance` 会注册为 `amap_maps_distance`。

## 4. 边界和限制

- 第一版实现握手型 MCP Streamable HTTP（`initialize`、`tools/list`、`tools/call`）；
- 当前未实现 2026 stateless MCP 的 `server/discover` 和按请求路由 Header；如果远端只接受该新协议，需要升级 Transport；
- 支持 JSON 响应和 SSE `data:` 响应；
- 每次调用受 MCP Client 超时限制，并统一转换为 Tool 错误；
- 不把高德工具写死为租房 Workflow；是否调用由模型和 Runtime 决定；
- 当前不实现 MCP Resources、Prompts、Tasks 扩展和 OAuth；
- 当前不缓存远程工具 Schema；后续可以增加带 TTL 的发现缓存。

## 5. 验收方式

离线测试使用 Fake MCP Transport 验证握手、工具发现、Schema 注册、远程调用和错误转换。真实高德测试必须显式启用 MCP、提供 Key，并单独执行，不能成为默认单元测试依赖。
