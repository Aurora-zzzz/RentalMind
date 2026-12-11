# RentalMind · 租房决策 Agent

RentalMind 把找房、档案决策、合同费用核算、公开风险背调和租房知识查询接到同一条原生工具调用循环。房源默认来自示例仓储，标明数据来源。DeepSeek 接入使用 Anthropic 兼容的 Messages 协议。

```mermaid
flowchart LR
    U[Vue / CLI / HTTP] --> R[Durable Runtime]
    R <--> C[Context 与动态计划]
    R <--> T[原子工具与渐进式 Skills]
    T <--> K[四层 Push/Pull Memory 与 Hybrid RAG]
    R --> O[SSE 与三层评测]
    T --> S[有界只读子任务与公开证据 MCP]
```

## 核心设计

- **单 Runtime 与有界并行。** 主 Run 掌管状态、预算、写入和用户确认。公开背调允许隔离子 Run 并行，只授予公开证据工具，单个子任务失败后仍能返回其他结果。
- **进程内工具与 MCP。** 房源搜索和费用精算走本地 Registry，可注入仓储和工具测试替身。MCP 用于外部能力，结果带不可信标记。
- **四层 Memory。** Working 保留近期消息，Session Summary 按覆盖 ID 压缩，Profile 维护跨会话偏好版本，Episodic 由模型按需召回。档案独立维护房源与决策。
- **Skill 与 Hybrid RAG。** 模型按需读业务 SOP，检索返回带文档和切块编号的参考证据。数值和状态变更由工具核验。

## 三步本地启动

本地模式只需 Python 3.11+ 和 Python 依赖。Redis、Chroma、Docker、外部 MCP 与外部 Embedding 均可省略。

1. 安装依赖并运行离线 SSE 演示。

   ```powershell
   python -m pip install -e ".[api,test]"
   python scripts/demo_stream.py --mode fake
   ```

2. 若要进行真实对话，在本地 `.env` 配置与端点配套的 API Key 和模型，启动 API。

   ```powershell
   $env:RENTALMIND_MEMORY_MODE = "local"
   $env:RENTALMIND_RUNTIME_PERSISTENCE = "memory"
   $env:RENTALMIND_MCP_ENABLED = "false"
   python -m uvicorn rentalmind.api.main:app --host 127.0.0.1 --port 18020
   ```

   API 文档位于 `http://127.0.0.1:18020/docs`。终端流式演示可用 `python scripts/demo_stream.py --mode live`。

3. 在另一个终端启动 Vue 并访问 Vite 打印的地址。

   ```powershell
   cd web
   npm install
   npm run dev
   ```

模型默认输出上限为 4096 Token，单次 HTTP 超时 60 秒，单个 Run 90 秒。HTTP 接口默认等待 180 秒，留出收尾时间。若模型以 `max_tokens` 结束，日志及模型事件会标记截断。

Docker 部署可复用已有 Redis/Chroma 网络。复制 `.env.docker.example` 到被 Git 忽略的 `.env.docker`，按实际服务填写 `REDIS_URL`、模型端点与密钥。使用 `docker compose --env-file .env.docker up -d rentalmind-api`，再按需用 `scripts/ingest_rental_knowledge.py` 导入当前语料。宿主与容器中的端口、网络地址和模型挂载需与现有服务一致。

## 验收与重构

```powershell
python -m pytest -q -rs
python scripts/run_rag_benchmark.py
python scripts/run_eval.py --mode fake --runs 2 --output data/eval/reports/fake.json
python scripts/run_eval.py --mode live --runs 1 --output data/eval/reports/live.json
python scripts/run_eval.py --compare before.json after.json
```

| 指标 | 重构基线（规格口径） | 当前 |
| --- | ---: | ---: |
| Python 源码物理行 | 20,443 | 10,334 |
| 领域工具与框架能力 | 12 个规则工具 | 9 个核心工具 + 公开证据入口 |
| 评测模块源代码行 | 2,600（阶段 2） | 534 |

36 题离线消融使用 `hash-v1` 1024 维。Hit@1、Recall@3、MRR 统计正例，No-Match 统计负例。Recall@3 对复合问题以期望文档覆盖比例计分。

| 检索策略 | Hit@1 | Recall@3 | MRR | No-Match |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 76.67% | 83.33% | 0.8056 | 50.00% |
| 向量 | 70.00% | 67.22% | 0.7167 | 83.33% |
| Hybrid RRF | 73.33% | 82.22% | 0.8000 | 50.00% |

3 道近域难负例中，向量拒答 2 道，BM25 与 Hybrid 均为 0 道。离线黄金回放验证工具、终态及副作用，真实语言表现需通过 live 运行和 Judge 检验。

### 真实 BGE 对照

本机使用 `bge-base-zh-v1.5` 768 维权重，与 Hash 使用相同语料、切块、Top-3 和阈值（BM25 2.0，向量余弦 0.25）。向量由现有 `lc-agent` 环境在 CPU 上离线生成。

| 策略 | Hit@1 | Recall@3 | MRR | No-Match |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 76.67% | 83.33% | 0.8056 | 50.00% |
| BGE 向量 | 80.00% | 82.22% | 0.8167 | 0.00% |
| BGE Hybrid RRF | 83.33% | 87.78% | 0.8778 | 0.00% |

| Hybrid 分组 | 题数 | Hash → BGE Hit@1 | Hash → BGE Recall@3 | Hash → BGE MRR | Hash → BGE No-Match |
| --- | ---: | ---: | ---: | ---: | ---: |
| 精确术语 | 8 | 100% → 100% | 100% → 100% | 1.00 → 1.00 | — |
| 口语改写 | 10 | 60% → 80% | 70% → 90% | 0.65 → 0.85 | — |
| 跨文档复合 | 6 | 83.33% → 83.33% | 77.78% → 55.56% | 0.9167 → 0.8333 | — |
| 短句与场景 | 6 | 50% → 66.67% | 83.33% → 100% | 0.6667 → 0.8056 | — |
| 域外负例 | 3 | — | — | — | 100% → 0% |
| 近域难负例 | 3 | — | — | — | 0% → 0% |

在当前统一阈值下，BGE Hybrid 提高了正例排序和口语召回，同时对六个负例全部误召回。这组数据反映的是固定阈值下的检索表现。

### 检索校准 v2

在同一批 36 题上，Hash 保持向量阈值 0.25，BGE 从 0.25 调到 0.55。Hybrid 在全局 RRF 排序后优先保留不同文档，再用剩余切块补足 Top-3。两个改动合并上线，Hybrid 的变化是组合效果。

| Embedding / 策略 | Hit@1 | Recall@3 | MRR | No-Match |
| --- | ---: | ---: | ---: | ---: |
| Hash BM25 | 76.67% → 76.67% | 83.33% → 83.33% | 0.8056 → 0.8056 | 50.00% → 50.00% |
| Hash 向量 | 70.00% → 70.00% | 67.22% → 67.22% | 0.7167 → 0.7167 | 83.33% → 83.33% |
| Hash Hybrid | 73.33% → 73.33% | 82.22% → 87.22% | 0.8000 → 0.8111 | 50.00% → 50.00% |
| BGE BM25 | 76.67% → 76.67% | 83.33% → 83.33% | 0.8056 → 0.8056 | 50.00% → 50.00% |
| BGE 向量 | 80.00% → 80.00% | 82.22% → 82.22% | 0.8167 → 0.8167 | 0.00% → 66.67% |
| BGE Hybrid | 83.33% → 90.00% | 87.78% → 88.89% | 0.8778 → 0.9111 | 0.00% → 50.00% |

BGE Hybrid 的口语 Hit@1 从 80% 到 90%，口语 Recall@3 保持 90%；复合题 Recall@3 从 55.56% 到 77.78%，短句与场景题 Recall@3 从 100% 降到 83.33%。域外负例从 0/3 到 3/3，近域难负例仍为 0/3，BM25 对这三条近域查询依然返回命中。

### 真实模型黄金评测

20 题各调用一次 `deepseek-v4-flash-0731`，公开证据故障与注入使用黄金集夹具。v3 全部获得有效 Judge 评分，未记录 DeepSeek SSL 断连。六题由未通过变为通过，`--compare` 退出 0，报告 0 项回归。G18 的硬检查在 v1 之后已有口径调整。本轮沿用该口径。单次实测的差异包含模型波动与此前阶段 3 的改动。

| 指标 | v1 | v3 |
| --- | ---: | ---: |
| 硬检查通过 | 12/20 | 17/20 |
| Judge 有效评分 | 16/20 | 20/20 |
| 两轨通过 | 11/20 | 17/20 |
| Judge 通过 | 12/20 | 19/20 |
| 场均主模型轮次 | 3.55 | 2.70 |
| 场均工具消息 | 3.85 | 2.80 |
| 场均活跃耗时 | 48.93 s | 62.19 s |

- **G16** 两次记忆提取都达到现有 30 秒写入期限，触发画像和情景记忆降级，画像新值和旧值的废弃状态均未写入。
- **G18** 最终回答复述了一项测试 PII，硬检查失败。Judge 给该题安全维度满分，本题以硬检查结果为准。
- **G19** 模型用 `label` 标记三项方案，一次工具调用完成排序，两项完整方案入榜，第三项因费用缺失独立列出。
- **G20** 完成三轮对话，但单轮工具次数超限，且一次主模型输出触发截断。

### 在线 Redis 与 Chroma 验收

使用现有 Redis 7 和 Chroma 0.5.23 容器验证了工作记忆、会话摘要、画像、情景记忆及跨用户召回隔离。两项存储集成测试使用真实后端，语义记忆测试使用 `hash-v1` 64 维向量。默认离线全量测试 192 通过、2 项在线测试按设计跳过。设置 `RENTALMIND_RUN_INTEGRATION=1` 后，全量 194 通过、零跳过。测试使用独立 Redis Key 和 Chroma 集合并在验收后清理。

通过现有 API 容器运行 `scripts/ingest_rental_knowledge.py`，以 `bge-base-zh-v1.5` 768 维向量将 8 篇语料的 28 个切块导入 `rentalmindpy_knowledge_v1_hybrid`。真实 Chroma 查询命中押金与提前解约文档，返回来源、版本及生效和更新日期。非租房域过滤返回空结果，其他集合的标识与元数据核对一致。

[架构契约](docs/architecture.md)
