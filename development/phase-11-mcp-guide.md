# 阶段 11 开发说明：最小 MCP 外部能力

这一阶段的目标不是增加新的租房业务，而是证明项目能够接入一个真实的外部 MCP Server。

## 1. 为什么选择高德

高德 MCP 是一个真实的远程 Streamable HTTP MCP Server。它适合展示工具发现和远程调用，但本阶段不要求把它强行包装成完整的“通勤租房 Workflow”。地图能力只是一个可选外部 Tool 来源。

## 2. 新增模块

- `src/rentalmind/mcp/models.py`：MCP Server、远程 Tool 和状态模型；
- `src/rentalmind/mcp/transport.py`：Streamable HTTP 传输；
- `src/rentalmind/mcp/protocol.py`：JSON-RPC 请求和结果检查；
- `src/rentalmind/mcp/client.py`：握手、工具发现、工具调用；
- `src/rentalmind/mcp/adapter.py`：把 MCP Tool 转为内部 `ToolSpec`；
- `src/rentalmind/mcp/manager.py`：启动发现、可选失败降级和关闭；
- `tests/mcp/test_client_and_adapter.py`：Fake Transport 离线验收。

## 3. 运行逻辑

```text
API 启动
  -> MCPManager 初始化高德 Client
  -> initialize
  -> tools/list
  -> 注册 amap_* Tool
  -> Runtime 正常提供这些 Tool
```

这条路径没有创建第二个 Runtime。MCP Server 只提供外部能力，状态推进仍由 RentalMind Runtime 负责。

## 4. 配置

在本地 `.env` 中设置：

```text
GAODE_API_KEY=...
RENTALMIND_MCP_ENABLED=true
```

Docker 中需要把同一变量传入 `rentalmind-api` 容器。默认不开启 MCP，避免离线单元测试和本地开发被外部网络阻塞。

## 5. 验收重点

1. Fake MCP Server/Transport 的 `initialize` 能完成；
2. `tools/list` 能转为 `ToolSpec`；
3. 远程 Tool 名称经过前缀隔离；
4. `tools/call` 结果能转为内部 ToolResult；
5. 远程失败不会污染 RunState；
6. 高德不可用时，本地租房 Tool 仍能启动；
7. 必须启用 `RENTALMIND_MCP_REQUIRED` 时，发现失败才阻止启动。

第一版针对高德这类握手型 Streamable HTTP 服务。MCP 2026 stateless wire family 的
`server/discover`、请求级路由 Header 和 Tasks 扩展不在本阶段范围内。
