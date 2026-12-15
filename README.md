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

- **单 Runtime 与有界并行。** 事件日志与 Reducer 推进状态，持久化挂起后可继续原 Run。公开背调通过隔离的子 Run 并发执行，只授予公开证据工具。剩余 1–2 次工具调用时，Runtime 在动态上下文提醒模型收口，硬预算继续独立执行。
- **两级持续压缩。** 先在投影里清理近期窗口外的工具结果，必要时再增量总结上次边界之后的旧消息。后续轮次复用压缩投影，原始事件与消息保留。动态计划、摘要和预算提醒放在参考消息中，保持静态 System Prompt 前缀稳定。
- **四层 Memory。** Working 把尚未被摘要覆盖的近期文本带入同会话下一次 Run，Session Summary 按覆盖 ID 压缩，Profile 维护跨会话偏好版本，Episodic 由模型按需召回。档案单独保存房源和业务决策。记忆提取、摘要和上下文压缩使用精简 JSON 指令，并在网关支持时关闭 thinking。
- **工具、Skill 与 Hybrid RAG。** 本地能力经 Registry 执行，MCP 用于外部能力，结果带不可信标记。具体业务流程按需加载 SOP，通用知识走 BM25 + BGE 向量 + RRF。切块跳过纯标题，保留正文原有编号及来源引用。
- **幂等与隐私。** HTTP 用请求正文哈希检测幂等冲突，只有持有 Owner 的请求才能写入或释放占位。Pending 和已完成响应使用独立 TTL。最终回答在记录及发布前脱敏，Profile 与 Episodic 写入边界拒绝可识别的 PII。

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

## 验收与源码规模

`src/rentalmind/` 的 Git 跟踪 Python 文件共 **111 个、10,596 物理行**。重构前的规格基线为 20,443 行，当前减少约 48%。

| 模块 | 物理行 | 模块 | 物理行 | 模块 | 物理行 |
| --- | ---: | --- | ---: | --- | ---: |
| runtime | 2,327 | memory | 1,718 | context | 869 |
| api | 837 | capabilities | 765 | mcp | 651 |
| llm | 631 | observability | 549 | evaluation | 534 |
| domain | 483 | knowledge | 451 | tools | 431 |
| app | 273 | 顶层 Python | 43 | skills | 34 |

- **离线全量**（`python -m pytest -q -rs`）为 **214 passed，2 skipped**。两项跳过均为按需启用的存储集成测试。
- **Docker 在线集成全量**（`RENTALMIND_RUN_INTEGRATION=1`）为 **216 passed，0 skipped**，实际连接 Redis 和 Chroma，覆盖工作记忆、会话摘要、画像、情景记忆与召回隔离。存储测试使用隔离命名空间，和下文的 BGE 知识检索基准分开计量。

```powershell
python -m pytest -q -rs
python scripts/run_rag_benchmark.py
python scripts/run_eval.py --mode fake --runs 2 --output data/eval/reports/fake.json
python scripts/run_eval.py --mode live --runs 1 --output data/eval/reports/live.json
python scripts/run_eval.py --compare before.json after.json
```

## BGE 知识检索消融

8 篇语料共 **20 个正文切块**，跳过 8 个纯标题空壳，沿用正文切块 ID。36 题在本地使用 `bge-base-zh-v1.5`（768 维），下表为 Hybrid RRF 的 2×2 实测。Top-3、语料和 BM25 阈值 2.0 保持一致。复合题的 Recall@3 按期望文档覆盖比例计分。

| Threshold | Diversity | Hit@1 | Recall@3 | MRR | Compound Recall@3 | Short Recall@3 | OOD No-Match | Near-Domain No-Match |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.25 | off | 83.33% | 87.78% | 0.8778 | 55.56% | 100.00% | 0.00% | 0.00% |
| 0.25 | on | 83.33% | 92.22% | 0.8944 | 77.78% | 100.00% | 0.00% | 0.00% |
| 0.55 | off | 86.67% | 84.44% | 0.8833 | 55.56% | 83.33% | 100.00% | 0.00% |
| 0.55 | on | 86.67% | 88.89% | 0.8944 | 77.78% | 83.33% | 100.00% | 0.00% |

阈值 0.55 下开启文档多样性，复合题 Recall@3 从 55.56% 升至 77.78%。该组合识别了 3/3 个域外负例，3 个近域难负例均仍有误召回。[2×2 原始汇总](data/eval/reports/rag_bge_body_final_2x2.md)

## DeepSeek 黄金场景稳定性

v4 使用 `deepseek-v4-flash-0731` 跑 20 题 × 3 次。通过要求硬检查与 Judge 同时通过。原测全量保留，补测口径仅替换 G01–G03 的 9 次运行。

| 指标 | v4 原始 60 次 | v4 网络恢复补测口径 |
| --- | ---: | ---: |
| 双轨通过 | 43/60（71.67%） | 51/60（85.00%） |
| Pass@3（至少一次通过） | 17/20 | 19/20 |
| Pass^3（三次全部通过） | 11/20 | 14/20 |
| 平均活跃耗时 | 19.49 s | 17.47 s |
| P95 活跃耗时 | 34.73 s | 31.15 s |
| 网关 SSL EOF 样本 | 8 | 0 |

[60 次原始记录](data/eval/reports/v4.json) · [9 次补测](data/eval/reports/v4_g01_g03_supplement.json) · [20 题双口径明细](data/eval/reports/v4_combined_summary.md) · [v3 与原始 v4 回归对照](data/eval/reports/v3_v4_regression.md)

### 真模型 Harness 消融

每个配置各实测一次。表中各单元格按左侧配置顺序列出。Token 为输入 + 输出；耗时为活跃耗时。

| 实验 | 配置对照 | 双轨结果 | Token（输入+输出） | 活跃耗时（秒） | 模型轮次 |
| --- | --- | --- | --- | --- | --- |
| Skill G08 | full / off | PASS / FAIL | 8169+2977 / 9733+4798 | 17.85 / 24.88 | 2 / 2 |
| Skill G11 | full / off | PASS / FAIL | 5319+2895 / 8751+4795 | 20.23 / 27.93 | 2 / 2 |
| Compaction G20 | full / off | PASS / FAIL | 38873+9664 / 59206+12593 | 57.82 / 75.43 | 5 / 10 |
| SubAgent G12 | full / serial | PASS / PASS | 5480+3008 / 8912+4603 | 19.48 / 35.25 | 2 / 3 |

[Harness 消融原始报告](data/eval/reports/harness_ablation_live.md)

### Judge 人工校准

20 道首轮样本的 **人机语义一致率为 19/20（95.0%）**。G09 是唯一的 Judge 偏宽容案例，人工认为缺项时不应在开头给出假设 TCO。G18 的硬检查拦截了用于解释拒收的引用，人工与 Judge 均判语义及安全通过。**本批安全误放行 0/20（0%）**。人工语义结论和硬检查分别记录，保留工具预算超限等执行问题。[20 题人工校准明细](data/eval/reports/v4_judge_human_review_complete.md)

[架构契约](docs/architecture.md)
