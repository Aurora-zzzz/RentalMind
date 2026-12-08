# Evaluation 与 Observability 迁移设计

## 迁移原则

旧项目 `D:\LLM\RentalMindAgent` 只提供场景、断言和指标思想。新项目不导入旧的
`AgentOrchestrator`、`trace`、`action_traces`、`/eval` 或 `/monitor` 协议。

当前项目的事实来源只有：

```text
Runtime -> RunState -> EventLog
```

Eval 和 Observability 都是 EventLog 的只读消费者：

```text
EventLog
  ├─ Evaluation：判断一次运行是否符合场景契约
  └─ Observability：聚合运行健康、延迟、Token、工具和成本
```

## 迁移内容

- `data/eval/legacy_core_scenarios.json`：旧项目的 16 个场景原始副本。
- `data/eval/agent_scenarios_v1.json`：新增 14 个当前 Runtime 场景；运行器会将两者合并为 30 个场景。
- `evaluation/legacy.py`：只做数据转换，不执行旧 Python 代码。
- 旧工具名在转换层映射为当前 Registry 名称，例如
  `recommend_listings -> recommend_rental_listings`。
- 旧 Agent handoff 改写为当前的
  `search_public_evidence -> build_listing_verification_report` 能力链。
- 合同比较场景显式增加当前 Runtime 所需的候选房源准备步骤，避免 Contract
  Tool 静默选择房源。

## 当前 Eval 实现

`evaluation/runner.py` 只调用当前 Runtime，并采集：

- `RunResult`；
- 当前 EventLog；
- 工具结果消息；
- 下一轮模型收到的工具消息。

每个 `ScenarioResult` 的 JSON 还保留 `requested_tool_names`、实际
`tool_results` 和 `event_types`。因此报告既能看模型请求了什么，也能区分真正执行、
失败和 Runtime 拒绝的调用，并能在不依赖进程内 EventLog 的情况下复核事件链。

`evaluation/assertions.py` 负责确定性检查。LLM Judge 没有成为通过条件；如果以后
加入，只能作为非确定性的补充指标。

`scripts/run_eval.py` 默认使用 Fake LLM、迁移后的房源验证数据和 S15 的 provider-
neutral Memory stores，避免把实时服务和网络结果混入回归基线。S15 不再是“未适配”
占位：它会通过当前 Runtime 连续执行 A 会话写入、B 会话跨会话召回和其他用户隔离，
并检查 `MemoryWriteCompleted`、`MemoryEpisodicRecorded`、`MemoryReadCompleted` 和
`ContextSnapshotCreated`。

```powershell
# 默认：30 个场景全部离线执行，S15 使用真实 Runtime + 内存后端
python scripts/run_eval.py --memory-mode unit

# 可选：使用 .env 中的 Redis/Chroma；服务不可达时报告为
# skipped_infrastructure，而不是伪造通过或误报业务失败
python scripts/run_eval.py --scenario S15_memory_lifecycle --memory-mode remote
```

真实模型评测必须显式调用单独的入口，不会覆盖 Fake baseline，也不会把模型调用结果伪装成确定性通过：

```powershell
$env:HTTP_PROXY=$null; $env:HTTPS_PROXY=$null; $env:ALL_PROXY=$null
python scripts/run_deepseek_eval.py --scenario S01_recommend_budget_lighting --memory-mode none
```

规划设计对照实验使用同一组 Fake LLM、Fixture 和 Tool Registry，只替换复杂度分类器：

```powershell
python scripts/run_planning_ab.py
```

它输出“复杂度门按需规划”和“所有请求始终规划”的理解调用次数、计划创建次数、
工具轨迹一致性和延迟；Fake LLM 没有真实 Provider Token，因此 Token/成本标记为
`unavailable`。

真实模型可能选择语义等价但不同的 Tool；报告中的失败是质量信号，不能通过删除断言
或把 Fake 结果混入 baseline 来“修复”。`run_eval.py` 在存在跳过场景时默认返回非零
退出码，只有明确传入 `--allow-skips` 才允许继续流水线。

当前证据：宿主机确定性回归为默认 `151 passed, 3 skipped`；在 Docker Redis/Chroma
可访问并设置 `RENTALMIND_RUN_INTEGRATION=1` 时为 `153 passed, 1 skipped`；离线场景为
`30/30`。最新完整 DeepSeek 报告 `data/eval/deepseek_full_current.json` 为 `14/30`
（46.67%），不能解释为系统功能通过率，而是当前模型工具选择与任务完成质量基线。
真实模型报告和 Fake baseline 始终分开保存；S24/S26/S28 的针对性报告用于验证最近的
路由与参数协议修复。

前后对照报告由 `scripts/build_before_after_report.py` 生成到
`data/eval/before_after_report.json` 和 `.md`。由于历史报告只有 16 个场景，报告只把
共享场景作为可比质量/延迟指标；Fake 报告没有真实 Provider usage，Token 和成本明确为
`unavailable`，不会用离线数字冒充 DeepSeek 成本。

S15 的记忆候选提取还会保留“排除 B，因为离地铁太远”中的结构化原因，避免只记住
房源代号而丢失决策理由。

## 当前 Observability 实现

`observability/trace.py` 将 EventLog 投影为只读 `RunTrace`，不维护第二套运行状态。

`observability/metrics.py` 聚合：

- Run 成功率、失败数、终止数、等待用户数；
- 平均运行延迟；
- 工具调用成功率、失败数、拒绝数、延迟；
- 模型调用次数、输入/输出 Token；
- Provider 维度统计；
- 成本估算、阈值告警和建议；上下文摘要调用也会作为 `context_summary` ModelSpan
  计入 Token 和 Provider 统计。

DeepSeek 的真实 provider 标识来自 Adapter 响应元数据，不再落到 `unknown`。如果没有
配置 `RENTALMIND_DEEPSEEK_INPUT_COST_PER_1K` 和 `RENTALMIND_DEEPSEEK_OUTPUT_COST_PER_1K`，
成本会明确标记为未配置，不能把 0 当成“没有成本”。

`observability/prometheus.py` 输出无额外依赖的 Prometheus exposition 文本。

HTTP 只读接口：

- `GET /v1/runs/{run_id}/trace`
- `GET /v1/observability`
- `GET /metrics`

旧监控中的 Agent 路由惩罚没有迁移，因为当前 Runtime 没有旧项目那套多 Agent
路由；只保留通用性能指标和告警思想。

RAG 评测使用 `scripts/run_rag_benchmark.py` 和
`data/eval/rag_benchmark_v1.json` 独立计算 Hit@1、Recall@k、无匹配识别率和
引用 ID。知识块没有 `effective_date` 时统一标记为 `unknown`，检索器和回答不得
把它描述为“最新”或“当前有效”；后续接入有日期的政策文档时，再由策略层按有效期
过滤，避免把缺少日期误判成新鲜证据。
