# RentalMindAgentPy 面试交付说明

本文只引用当前仓库的实现和验收产物。历史逐项评审请看
`project-review-response.md`，但它不是当前数字的权威来源；当前数字以
`goal-gates.md`、`evaluation-observability.md` 和 `data/eval/` 下的最新报告为准。

## 一句话介绍

这是一个以单一 Runtime 为执行控制中心的租房决策 Agent：模型负责选择下一步动作，
Runtime 负责状态推进、Context、预算、Tool/Policy、事件和终止；领域 Tool、RAG、四层
Memory 与可观测投影都通过统一边界接入。

## 面试时先讲主链路

```text
HTTP / CLI
  -> Runtime.run / resume
  -> RunState + EventLog + ContextSnapshot
  -> DeepSeek 或 Fake LLM
  -> ToolRegistry / Policy / ToolExecutor
  -> ToolResult 写回协议 messages
  -> 下一轮模型或最终回答
  -> Trace / Metrics / MemoryWriter
```

Runtime 是唯一执行控制中心。Workflow/Agentic Task 只描述受约束的领域目标和选项，
不能自行启动第二个 Agent Loop；Memory、RAG 和 Observability 都是 Runtime 的消费者或
能力适配器，不分别维护另一套事实状态。

## 技术取舍与可展开的问题

### 为什么普通请求不强制做意图 LLM

先用复杂度门判断单目标、多步骤、歧义和多意图。普通单目标请求直接进入 Runtime，
复杂请求才做一次有界 Understanding/Plan Compiler。离线 A/B 实验中，29 个场景的
工具轨迹两臂均为 `29/29`，复杂度门只运行 5 次理解，而始终规划臂运行 30 次；这
证明的是调用开销取舍，不是开放域真实质量保证。

### 为什么工具结果必须回到模型消息

Tool 调用由 Runtime 记录 `ToolCallRequested`，执行后的 `ToolResult` 同时进入
EventLog、RunState messages 和下一轮模型请求。这样模型看到的是完整协议历史，审计者
还能从事件链复算工具轨迹，避免把工具结果直接拼接成最终回答。

### Memory 如何分层

只保留四层：当前会话 Working Memory、会话 Summary、跨会话 User Profile、历史
Episodic Memory。LLM 只生成候选记忆，`MemoryWriter` 根据规则、用户边界、脱敏和
幂等约束决定是否写入；Redis/Chroma 的集成验收和 S15 生命周期报告证明了跨会话读写，
但不宣称完整生产级并发 CAS 或 PII 治理。

### 如何证明 Agent 不是“运行一次看起来能用”

EventLog 是事实源，Trace、Metrics、Prometheus、场景评测和 Memory 生命周期报告都是
只读投影。当前有 30 个离线中文场景，Fake 回归为 `30/30`；最终真实 DeepSeek 全量
报告为 `27/30（90.0%）`，另有 8 个重点场景各重复 3 次为 `24/24`。失败场景保留
工具轨迹和事件链，不用 Fake 结果覆盖；面试时应主动解释 S08/S09/S15 的边界。

## 当前真实能力与测试替身

| 能力 | 当前状态 |
|---|---|
| DeepSeek | 容器内通过统一 Runtime 真实调用；Trace 记录 provider/model/Token |
| 房源 | 本地演示 Fixture，不是实时库存 |
| RAG | 独立 Chroma knowledge collection；有 Hit@1、Recall@k 和无匹配评测 |
| MCP | 可选高德 Streamable HTTP Tool 发现/调用；不宣称完整 Resources/Prompts/Tasks 生命周期 |
| Memory | Redis + Chroma 真实集成；离线测试使用 provider-neutral 替身 |
| HTTP | Docker API 长期运行入口；默认单 API 副本、Redis Runtime 持久化 |
| 认证 | 尚未实现；`user_id` 是客户端声明的资源边界，不是身份认证 |

## 可复现证据

- 当前宿主回归：`169 passed, 3 skipped`；跳过项仍是宿主机 FastAPI 缺失和未显式启用的集成测试。
- Docker 集成回归：`153 passed, 1 skipped`；唯一跳过为宿主机 FastAPI 导入。
- 容器权威验收：`http_contract=PASS`、5D/5E Memory、`s15_remote_memory=PASS`。
- 真实 Context Compaction：`status=completed`、`compaction_count=1`，记录摘要模型 Token。
- 规划 A/B：`planning_ab_report.json`。
- 前后对照：`before_after_report.json/.md`；Fake 报告的 Token/成本明确为 unavailable。
- G10 最终真实全量：`data/eval/deepseek_g10_full_20261026.json/.md`，`27/30`。
- G10 稳定性面板：`data/eval/deepseek_g10_stability_20261026.json/.md`，`24/24`，
  含每个重点场景的平均/最大延迟。

## 必须主动说明的边界

项目定位是可审计的面试级 Agent 工程样例，不是生产平台。当前不提供完整用户认证、
多副本分布式一致性、exactly-once 副作用、实时房源 Provider、无限上下文或完整 MCP
协议平台。真实模型 30 场景的通过率必须以报告为准，不能用确定性 Fixture 的 `30/30`
表述为开放域可靠性；当前真实全量是固定集 `27/30`，稳定性是固定重点场景 `24/24`。

