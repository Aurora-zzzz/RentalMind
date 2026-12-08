# HTTP Agent API 契约

**状态：阶段 11 已实现长期运行适配层、有界 Agentic Task 续接和可选 MCP Tool 发现**

HTTP 层只是 Runtime 的进程边界，不是第二个 Agent。它负责接收请求、生成会话标识、限制并发、映射错误和返回 Run 结果；模型回合、Tool 调用、Memory 读写、预算和终止状态仍由唯一的 Runtime 管理。

## 1. 运行入口

```powershell
cd D:\LLM\RentalMindAgentPy
docker compose --env-file .env.docker.example up -d rentalmind-api
```

API 监听宿主机 `18020`（可由 `RENTALMIND_API_PORT` 修改），容器内监听 `8000`。Swagger 地址为 `http://localhost:18020/docs`。

API 容器复用 `echomind-echomind:latest` 依赖镜像，但不启动 EchoMind 的业务容器；它通过外部网络 `rentalmind_rentalmind-network` 访问仍在运行的 `rentalmind-redis` 和 `rentalmind-chromadb`。

## 2. 健康检查

### `GET /health/live`

只检查 HTTP 进程是否能响应，不访问外部依赖：

```json
{"status": "ok"}
```

### `GET /health/ready`

检查 Runtime 已装配、Redis 可 ping，以及远程模式下 Chroma heartbeat。MCP 是可选外部依赖，不会因为高德不可用而让本地租房能力整体不可用。成功返回：

```json
{
  "status": "ok",
  "runtime": "ok",
  "redis": "ok",
  "chroma": "ok",
  "memory_mode": "remote",
  "mcp": "disabled"
}
```

`mcp` 可为 `disabled`、`ok`、`unavailable` 或 `starting`。Redis/Chroma 不可用时仍返回 `503`；可选 MCP 不可用时只反映在 `mcp` 字段中。

`build_id` 是当前挂载源码树的指纹。容器验收会将它与运行中进程的值比较；如果源码
已经更新但 Uvicorn 进程没有重启，会报告 stale API process，而不是继续使用旧接口。

外部依赖不可用时返回 `503`，而不是假装 Agent 可用。

## 3. 对话接口

### `POST /v1/chat`

请求：

```json
{
  "message": "帮我比较这两套房源",
  "user_id": "demo-user",
  "session_id": "optional-existing-session",
  "run_id": null,
  "task_id": null,
  "request_id": "client-message-001"
}
```

`message` 必填且最多 8000 字符；没有提供 `session_id` 时，API 生成新的会话标识。没有 `run_id`、`task_id` 时创建新 Run；携带 `run_id` 时恢复同一个 `WAITING_USER` Run；携带 `task_id` 时创建新 Run 并继续已有 Agentic Task。相同 `session_id` 的请求可共享四层 Memory，但 `session_id` 本身不会隐式恢复 Run 或 Task。`request_id` 用于客户端重试去重。

当启用 Redis Runtime 持久化时，`request_id` 先以原子 `PENDING` claim 占位；同一请求的并发首次提交会返回 `409 request_in_progress`，完成后才缓存最终响应。完成写入带 owner token/CAS，过期的旧 Worker 不能覆盖新 claim；Worker 崩溃时的孤立 PENDING 仍依靠 TTL 回收，客户端应继续使用稳定的 `request_id`，且这不是 exactly-once 保证。

响应：

```json
{
  "run_id": "...",
  "session_id": "...",
  "status": "completed",
  "answer": "...",
  "error": null,
  "waiting_reason": null,
  "iterations": 2,
  "tool_calls": 1,
  "failed_tool_calls": 0,
  "last_event_seq": 8,
  "task_id": null,
  "task_status": null
}
```

响应中的 `iterations`、`tool_calls`、`failed_tool_calls` 和 `last_event_seq` 来自 RunResult，不由 API 重新计算。这样可以直接把运行行为和 Event Log 对齐。

当 Run 返回 `waiting_user` 时，客户端必须保存响应中的 `run_id`。用户补充信息时继续携带该 `run_id` 和 `session_id`，服务端会追加 `RunResumed` 与新的 `UserMessageAppended`，再进入原 Runtime 循环。一个 Session 已经存在等待中的 Run、但请求没有携带 `run_id` 时，API 返回 `409 active_run_requires_resume`，避免创建多个悬挂 Run。

当用户希望继续一个已经完成的租房任务时，客户端携带 `task_id` 和同一个 `session_id`。服务端会创建新的 Run，但不会创建新的 Task；候选房源、调整记录和用户反馈会继续从 TaskStore 中读取。

### `GET /v1/tasks/{task_id}`

返回 Agentic Task 的只读状态，包括当前约束、候选房源引用、搜索轮次、调整次数和当前 Workflow 给出的合法调整选项。该接口不推进任务，也不调用模型。

### `GET /v1/runs/{run_id}`

该接口返回持久化 Run 的只读状态，支持页面刷新和进程重启后的恢复查询。可以通过 `user_id` 和 `session_id` 查询参数校验所有权。找不到 Run 返回 `404`，所有权不匹配返回 `403`。

### `GET /v1/runs/{run_id}/trace`

Trace 是从 EventLog 即时投影的只读结果，不保存第二套 trace 状态。调用时应提供
`user_id` 和 `session_id` 查询参数，服务端会先校验 Run 归属，再返回工具、模型、
上下文摘要、Token 和终止状态。当前项目未接入登录认证，因此这些字段仍是演示级
身份边界，不能替代真实认证中间件。

## 4. HTTP 语义和资源边界

`/v1/chat` 区分“HTTP 请求是否被接受”和“本次 Agent Run 是否成功”。只要请求已经进入 Runtime 并产生了 `RunResult`，HTTP 状态码就是 `200`，由响应中的 `status` 表达 `completed`、`waiting_user`、`failed` 或 `terminated`。这样不会把模型失败、工具失败和 HTTP 传输失败混成一类。

| 情况 | HTTP | 处理 |
|---|---:|---|
| 空消息或非法请求体 | 400/422 | 请求不进入 Runtime |
| Runtime 尚未就绪 | 503 | 不执行模型调用 |
| LLM/Tool/理解失败但 Runtime 已收尾 | 200 | `status=failed`，返回稳定错误和 Run 统计 |
| Runtime 达到自身 deadline/预算 | 200 | `status=terminated`，返回终止原因和 Run 统计 |
| HTTP 外层超时且没有拿到终端 RunResult | 504 | 只作为 Runtime 收尾失败时的传输兜底 |
| 未预期异常 | 500 | 记录服务端日志，返回稳定错误文本 |
| 同时运行数超过并发上限 | 排队 | 由进程内 Semaphore 限制，不创建额外 Agent |

默认每个进程最多同时执行 4 个 Run，单次 HTTP 请求上限为 35 秒。Runtime 自身仍有最大迭代次数、Tool 调用预算、失败预算和 30 秒 Run deadline；HTTP 超时不是替代 Runtime 预算，而是外层最后一道边界。Runtime 收到取消时会先追加终止事件并完成一次 Memory 收尾。

## 5. 前端边界

`web/` 是面试演示用的轻量 Vue 客户端，只调用 `/health/live`、`/health/ready` 和 `/v1/chat`。它不复制旧前端的监控、评测、Trace 和旧 `/chat` 协议。开发时：

```powershell
cd D:\LLM\RentalMindAgentPy\web
npm install
npm run dev
```

Vite 将 `/api/*` 代理到 `http://localhost:18020/*`。如果不需要 UI，可直接使用 Swagger；前端不属于 Runtime 的状态所有者。
