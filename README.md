# RentalMindAgentPy

> This repository is a public, sanitized learning/demo package. It contains no
> API keys, local model weights, Redis data or Chroma data. The default Docker
> path uses deterministic `hash-v1` embeddings and in-memory Runtime/Memory
> stores; configure DeepSeek locally before starting the HTTP API.

## Public quick start

```powershell
Copy-Item .env.docker.example .env
# Edit .env and replace DEEPSEEK_API_KEY=replace-me with your own key.
docker compose up --build
```

The public Compose file starts the API demo at `http://localhost:18020`. It
does not require the private EchoMind image, the old RentalMind Docker
network, local BGE weights, Redis or Chroma.

For a local environment that reuses existing RentalMind containers, see
`docker-compose.local.example.yml`. That file is intentionally separate from
the public default and requires local-only image, network, model and Redis
configuration.

## Local Python quick start

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[api,test]"
Copy-Item .env.example .env
uvicorn rentalmind.api.main:app --app-dir src --host 127.0.0.1 --port 18020
```

The API path requires `DEEPSEEK_API_KEY`. Offline tests use Fake LLMs and do
not require a provider key.

阶段 4 实现的是最小 Python Runtime Kernel、统一 Capability Registry、Context Provider、DeepSeek LLM Adapter，以及请求复杂度门控和结构化 IntentSet。阶段 5A 冻结了四层 Memory 的数据模型和接口；阶段 5B 接入了 Redis/Chroma 只读适配和 Runtime 读取链路；阶段 5C 已接入 Run 结束后的 Memory 写入链路；阶段 5D 已完成与现有 RentalMind Redis/Chroma 容器的真实集成验收；阶段 5E 增加真实 Embedding 和语义 Episodic 召回；阶段 6 接入了第一个只读租房业务 Tool；阶段 7 接入了领域意图、受约束 Plan Compiler 和 Runtime 计划状态；阶段 8A 迁移了确定性房源推荐和当前会话决策闭环；阶段 8B 接入了比较、风险、看房清单和合同审查能力；阶段 8C 接入了独立租房知识 RAG、公开证据核验接口、纠纷事实摘要和 Redis 决策状态。

当前范围：

- 一个 Runtime Loop；
- 一个 RunState；
- 一个追加式 Event Log 和纯 Reducer；
- 一个 Fake LLM；
- 一个兼容 `ToolRegistry` 名称的统一 Capability Registry；
- 可组合的 Context Provider 与带预算的 ContextAssembler；
- DeepSeek Anthropic-compatible LLM Adapter；
- 保守的请求复杂度门控；
- 可验证的 IntentSet 和有界请求理解服务（离线规则版或可选单次 LLM 版）；
- 租房领域意图理解、Plan/PlanStep、计划校验和计划上下文；
- `search_rental_listings` 只读房源搜索 Tool、`recommend_rental_listings` 确定性推荐 Tool、比较/风险/看房清单 Tool、合同审查 Workflow 适配器、知识 RAG、公开证据核验、纠纷摘要、当前案件决策 Tool、内存演示 Repository 和统一应用装配入口；
- 测试工具和 Runtime 验收测试。
- FastAPI HTTP Agent 服务（`/health/*`、`/v1/chat`）和只调用新协议的轻量 Vue 前端。
- 从旧 RentalMindAgent 迁移的 Eval 场景，以及基于当前 EventLog 的 Trace、指标、成本和 Prometheus 观测投影。

房源演示数据默认使用 `data/demo/listings.json`（包含当前搜索示例所需的地铁元数据）。旧 RentalMindAgent 的完整 24 条演示 fixture 已迁移到 `data/demo/rentalmind_demo_listings_v1.json`；通过设置 `RENTALMIND_LISTINGS_PATH` 可以显式切换，不能将其误认为实时库存。

RentalMind 的 validation 快照也已转换为 `data/demo/rental_real_schema_v1_normalized.json`，包含 270 条规范化房源。它补充了上海城市范围推断、重复 ID 修复、来源和数据质量元数据；城市推断会明确记录在每条记录的 `normalization` 字段中，地铁字段缺失则保持为空，不会伪造通勤信息。

当前不包含 Workflow 执行 DSL、并行计划执行、urgency、生产级房源数据源、真实公开网页 Provider、MCP Resources/Prompts/Tasks 扩展、数据库迁移、流式响应、多 Agent、认证和分布式任务队列。阶段 11 已加入可选的高德 MCP Streamable HTTP Tool 发现和调用闭环。

阶段 5D 复用现有 `rentalmind-redis` 和 `rentalmind-chromadb` 容器，但使用独立 Redis 命名空间和独立 Chroma collection，不迁移、覆盖或删除旧 RentalMind/EchoMind 数据。阶段 5D 的验收脚本见 `scripts/check_memory_integration.py`；运行说明见 `development/phase-5d-development-guide.md`。

阶段 5E 增加了可替换的 EmbeddingProvider、版本化 v2 Chroma collection 和受用户边界约束的语义 Episodic 检索。默认 `hash-v1` 用于无模型测试；生产可显式配置 SentenceTransformers 或 OpenAI-compatible Embedding 服务。语义验收脚本见 `scripts/check_memory_semantic.py`。

阶段 5C/5D/5E 的 Memory 契约见 `docs/memory-contract.md` 和 `docs/embedding-contract.md`。它保留四层逻辑：Working Memory、Summary Memory、User Profile 和 Episodic Memory；默认使用 Redis 承载前两层、Chroma 承载后两层。当前已完成受约束的读写和语义召回链路；Run 结束后的 Session Summary 仍由 `MemoryWriter` 统一写入。长 Run 的 `RunContextCompactor` 使用一次受约束的 DeepSeek 摘要调用生成临时上下文投影，失败时确定性降级，不会开启第二个 Agent Loop。

阶段 8C 的租房知识 RAG 使用独立的 `rentalmindpy_knowledge_v1` collection。离线导入命令为 `python scripts/ingest_rental_knowledge.py`；`memory_mode=none` 的测试和演示使用内置确定性语料，不要求启动 Chroma。

## 在 RentalMind 网络中复用现有 Docker 基础设施

本项目不重新创建 Python 环境，也不重新构建镜像。`docker-compose.yml` 直接复用已有的 `echomind-echomind:latest` 依赖镜像，并加入现有 `rentalmind_rentalmind-network` 外部网络。容器内的 `redis` 和 `chromadb` 服务别名因此解析到 `rentalmind-redis` 和 `rentalmind-chromadb`，不会访问 EchoMind 的数据服务。模型目录通过挂载映射为容器内的 `/app/models/bge-base-zh-v1.5`。

运行前提是现有 RentalMind Redis 和 Chroma 容器已经启动。执行一次 BGE 运行时检查：

```powershell
docker compose --env-file .env.docker.example run --rm rentalmind-agent-py
```

该命令只验证 Python、Sentence Transformers、Torch 和本地 BGE 模型，不创建新镜像、不迁移数据，也不启动第二套 Redis/Chroma。宿主机本地测试继续使用 `.env` 中的 Windows 模型路径；容器运行使用 `/app/models/...`。容器内的 Redis/Chroma 地址由 Compose 覆盖为 `redis:6379` 和 `chromadb:8000`，对应 RentalMind 网络中的两个服务。

知识库导入也应在同一容器环境中执行，以确保写入 RentalMind 的 Chroma 服务：

```powershell
docker compose --env-file .env.docker.example run --rm rentalmind-agent-py scripts/ingest_rental_knowledge.py
```

该命令只写入本项目独立的 `rentalmindpy_knowledge_v1` collection，不会迁移或删除旧集合。

长期运行 HTTP Agent：

```powershell
docker compose --env-file .env.docker.example up -d rentalmind-api
Invoke-RestMethod http://127.0.0.1:18020/health/live
Invoke-RestMethod http://127.0.0.1:18020/health/ready
```

源码更新后必须重新创建 API 容器以加载新模块：

```powershell
docker compose --env-file .env.docker.example up -d --force-recreate rentalmind-api
docker compose --profile verify --env-file .env.docker.example up `
  --abort-on-container-exit --exit-code-from rentalmind-verify rentalmind-verify
```

`rentalmind-verify` 是容器方案的权威验收入口：它检查源码 build id、HTTP 路由、
Redis/Chroma、真实 Embedding 读写和 S15 Memory 生命周期。它不依赖宿主机 FastAPI，
也不会把外部服务故障标记为 skipped。

Swagger 位于 `http://localhost:18020/docs`。轻量 Vue 前端在 `web/`，开发时运行 `npm install` 和 `npm run dev`；它只调用新的 `/v1/chat` 协议，不兼容旧 RentalMind 后端的 `/chat`、监控和评测接口。完整 HTTP 契约见 `docs/http-api-contract.md`，阶段说明见 `development/phase-9-development-guide.md`。

普通单目标请求不会调用独立请求理解模型。只有复杂度门控判定为多目标、多步骤或存在明显歧义时，Runtime 才运行一次有界的请求理解；理解结果仍由 Runtime 接收并放入下一轮上下文。

设计契约见 `docs/`；当前验收台账见 `docs/goal-gates.md`，面试交付口径见
`docs/interview-guide.md`；真实 DeepSeek smoke test 见 `scripts/run_deepseek.py`。

API 的离线闭环验收（不会调用 DeepSeek）可以在复用镜像中运行：

```powershell
docker compose --env-file .env.docker.example run --rm --entrypoint python rentalmind-api scripts/check_http_api.py
```

## Eval 与 Observability

旧项目的场景数据已迁移，但旧 evaluator/monitor 执行器没有复制。转换和运行离线
场景：

```powershell
python scripts/migrate_legacy_eval.py
python scripts/run_eval.py
```

报告输出到 `data/eval/last_report.json` 和 `data/eval/last_report.md`。默认的
`--memory-mode unit` 会让 S15 通过当前 Runtime 使用 provider-neutral Memory stores
完成跨会话写入、召回和用户隔离，因此离线回归可覆盖全部 16 个场景；若要验证真实
基础设施，使用 `--memory-mode remote`。Redis/Chroma 不可达时会明确报告
`skipped_infrastructure`，不会伪造通过结果。

真实 DeepSeek 场景评测使用独立入口，避免把 Fake baseline 和付费模型结果混在一起：

```powershell
$env:HTTP_PROXY=$null; $env:HTTPS_PROXY=$null; $env:ALL_PROXY=$null
python scripts/run_deepseek_eval.py --scenario S01_recommend_budget_lighting --memory-mode none
```

该报告记录真实 provider/model、工具轨迹和确定性断言；模型选择了语义不同的工具时，
失败会保留为质量信号。若宿主机继承了不可用的本地代理，需像上例一样清理代理，或
直接通过 Docker API 验证真实调用。

最终 G10 评测证据：离线 30/30；当前源码容器内真实 DeepSeek 全量为 27/30（90.0%），
固定 8 个重点场景各重复 3 次为 24/24。完整报告分别见
`data/eval/deepseek_g10_full_20261026.json/.md` 和
`data/eval/deepseek_g10_stability_20261026.json/.md`；报告中的失败轨迹仍然保留，
不以 Fake 结果覆盖。成本单价未配置时只记录 Token 和 `not_configured`，不把成本 0
当作免费。

只读观测接口：

- `GET /v1/runs/{run_id}/trace`
- `GET /v1/observability`
- `GET /metrics`

它们都从 Runtime 的 EventLog 重算，不维护第二套运行状态或 trace 存储。
如果未配置 DeepSeek 单价环境变量，成本指标会明确标记为未配置；这不等于成本为零。

## 真实模型策略评测（P0–P8）

在已有场景回归之上，项目新增了独立的策略质量评测协议：把工程正确性与 Agent
任务质量分开，冻结 Rubric、单因素实验矩阵、10 个 holdout 场景和完整 provenance，
再用真实 DeepSeek 对 Planning、Context、Memory、RAG、Domain 和故障降级策略做
对照实验。实验报告不会把 Fake LLM 结果当作真实策略收益，也不会把没有配置价格的
Token 使用伪装成货币成本。

最终汇总见 `docs/strategy-experiment-final-report.md` 和
`data/eval/strategy/final_strategy_summary.json`。当前证据支持保留复杂度门、四层
Memory、当前 RAG、硬约束+软偏好推荐和显式失败降级；Context 样本仍不足以替换。
报告同时保留真实模型失败、保留集二值波动和样本规模限制，适合作为面试中的实验
设计与归因材料，而不是“所有请求都成功”的宣传数字。
