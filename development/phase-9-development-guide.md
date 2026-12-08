# 阶段 9 开发说明：长期运行 HTTP Agent 与轻量前端

## 1. 这一阶段要解决什么问题

前 8 个阶段可以在测试或脚本里装配 Runtime，但还没有一个长期运行的 HTTP 入口，也没有能展示完整闭环的用户界面。阶段 9 加入一个薄的 FastAPI 适配层和一个只调用新协议的 Vue 页面：

```text
HTTP 请求
  -> FastAPI 参数校验 / 会话 ID / 并发和超时边界
  -> 一个 RuntimeAssembly
  -> Runtime 主循环
  -> Tool Registry / Memory / LLM
  -> RunResult
  -> HTTP 响应
```

API 不拥有另一份对话状态，不解析 Tool call，不实现 Agent Loop。前端也不参与规划和工具选择。

## 2. 新增和修改的文件

### 后端 API

- `src/rentalmind/api/schemas.py`：定义 HTTP 请求、响应和健康检查模型；
- `src/rentalmind/api/lifecycle.py`：读取配置，创建一次 RuntimeAssembly，管理进程生命周期；
- `src/rentalmind/api/main.py`：定义 `/health/live`、`/health/ready` 和 `/v1/chat`，只做 HTTP 适配；
- `src/rentalmind/api/__init__.py`：导出 `app` 和 `create_app`；
- `src/rentalmind/app/bootstrap.py`：允许注入 EventLog，使长期进程可以设置有界事件保留；
- `src/rentalmind/runtime/events.py`：增加按 Run 数量的有界保留，避免 API 进程内存无限增长；
- `tests/api/test_main.py`：使用 Fake LLM 验证健康检查、请求响应和空消息校验；
- `tests/runtime/test_event_log_retention.py`：验证事件保留淘汰最旧 Run；
- `tests/runtime/test_cancellation.py`：验证调用方取消时 Runtime 仍记录终止事件并完成 Memory 收尾；

### 运行与部署

- `docker-compose.yml`：加入长期运行的 `rentalmind-api` 服务，复用现有镜像、模型挂载、RentalMind 外部网络、Redis 和 Chroma；
- `.env.docker.example`：加入 API 端口、并发、事件保留、超时和 CORS 配置；
- `pyproject.toml`：声明 `api` 可选依赖组；
- `.gitignore`：忽略前端依赖和构建产物；

### 前端

- `web/package.json`：Vue/Vite 依赖和构建命令；
- `web/vite.config.js`：本地开发时把 `/api` 代理到 API 端口；
- `web/src/lib/api.js`：唯一的 HTTP 客户端；
- `web/src/App.vue`：最小聊天页面、会话 ID 和健康状态展示；
- `web/src/styles.css`、`web/src/main.js`、`web/index.html`：页面入口和样式；

旧 `RentalMindAgent/frontend` 没有整体复制。旧页面绑定了旧 `/chat`、`/skills`、`/monitor`、`/eval` 和 Trace 协议，会重新制造第二套接口语义；本阶段只保留“聊天 + 健康检查 + Swagger 入口”这条闭环。

## 3. 启动步骤

### 3.1 先确认基础设施

```powershell
docker ps --filter name=rentalmind-redis --filter name=rentalmind-chromadb
docker network inspect rentalmind_rentalmind-network
```

两个基础设施容器必须在 `rentalmind_rentalmind-network` 上运行。不要为了新 API 再启动 EchoMind 的 Redis/Chroma。

### 3.2 校验和启动 API

```powershell
cd D:\LLM\RentalMindAgentPy
docker compose --env-file .env.docker.example config --quiet
docker compose --env-file .env.docker.example up -d rentalmind-api
Invoke-RestMethod http://127.0.0.1:18020/health/live
Invoke-RestMethod http://127.0.0.1:18020/health/ready
```

启动后应看到容器健康，ready 响应中 `runtime`、`redis`、`chroma` 都是 `ok`。

### 3.3 启动前端

```powershell
cd D:\LLM\RentalMindAgentPy\web
npm install
npm run dev
```

打开 Vite 输出的地址即可。也可以跳过前端，直接打开 `http://localhost:18020/docs`。

## 4. 为什么 API 复用旧镜像但不复用旧 Agent

旧 EchoMind 镜像已经包含 FastAPI、Uvicorn、Torch 和 Sentence Transformers，复用它可以避免再造 Python 环境；源码挂载的 `/app/src` 则确保实际加载的是本项目。

旧 RentalMind 后端的 `AgentOrchestrator`、`IntentRecognizer` 和 `MemoryManager` 带有另一套循环、协议和状态所有权，不能直接嵌入新 Runtime。阶段 9 只迁移 HTTP/视觉层概念，业务执行仍走新 Runtime。

## 5. 验收清单

### 本地离线验收

```powershell
cd D:\LLM\RentalMindAgentPy
python -m compileall -q src tests
python -m pytest -q
```

宿主机若没有 FastAPI，`tests/api/test_main.py` 会明确跳过；这不代表 API 失败。
宿主机不是 API 的权威运行环境。当前复用的基础镜像包含 FastAPI/Uvicorn/httpx，
但不包含 pytest，因此 API 和真实 Memory 必须在 Compose 容器中验收。

```powershell
docker compose --env-file .env.docker.example run --rm --entrypoint python rentalmind-api scripts/check_http_api.py
```

现在的权威验收入口是 Compose `verify` profile。它会等待 API 的 `ready` healthcheck，
校验当前源码 build id 和 OpenAPI 路由，然后执行真实 Redis/Chroma 5D、5E 以及 S15
跨会话 Memory 验收；任一基础设施不可用都会返回非零退出码，不会静默跳过：

```powershell
docker compose --profile verify --env-file .env.docker.example up `
  --abort-on-container-exit --exit-code-from rentalmind-verify rentalmind-verify
```

每次源码部署后先执行：

```powershell
docker compose --env-file .env.docker.example up -d --force-recreate rentalmind-api
```

`/health/ready` 返回的 `build_id` 与挂载源码不一致时，验收会报告 stale API process，
因此不会把旧进程误认为新代码已经生效。

如果在本地 Python 环境安装了 `.[api,test]`，也可以运行 `python -m pytest -q tests/api`；测试会注入 Fake LLM，不会请求 DeepSeek。

### 运行态验收

1. `/health/live` 返回 200；
2. `/health/ready` 返回 200 且 Redis/Chroma 均为 `ok`；
3. 容器状态为 `healthy`；
4. Swagger 能看到 `/v1/chat` 的请求和响应模型；
5. `scripts/check_http_api.py` 使用 Fake LLM 覆盖最终回答、会话 ID 和健康检查；本地 pytest 还覆盖空消息校验；
6. Runtime/HTTP 失败以 `RunResult.status` 表达，只有请求或服务边界错误使用 4xx/5xx；
7. 旧的阶段回归测试仍通过；
8. 真实 DeepSeek 请求只在明确需要时发送，避免把健康检查当成付费模型调用。

## 6. 当前刻意保留的简化

- 事件日志只在单进程内保留最近 N 个 Run，不宣称是持久化审计库；
- API 是单进程并发边界，不是分布式任务队列；
- 前端不实现流式输出、登录、上传、监控和评测；
- 每个请求的 `session_id` 共享 Memory，但不会把已结束 Run 重新打开；
- CORS 由环境变量配置，生产部署还应在反向代理层增加 TLS、认证和限流。
