# RentalMindAgentPy 总体架构契约

**状态：阶段 11 已完成可选高德 MCP Streamable HTTP 工具发现与调用适配**  
**范围：Runtime 内核、统一能力注册、Context Provider、DeepSeek LLM Adapter、复杂度门控、领域 IntentSet、Plan/PlanStep、四层 Memory、真实 Redis/Chroma 集成、语义 Episodic 检索、租房知识 RAG、公开证据核验接口、纠纷摘要、HTTP Agent API、轻量前端、可选 MCP 外部 Tool，以及内存演示数据上的搜索、推荐、比较、风险筛查、看房清单和合同审查能力。**

## 1. 目标与非目标

### 1.1 目标

RentalMindAgentPy 采用一个统一的 Agent Runtime，负责一次运行的状态、模型回合、能力调用、事件记录、预算和终止判断。领域能力以 Tool、Workflow 和有界 Agentic Task 形式注册到 Runtime 中。

本阶段要冻结以下事实：

1. 一次运行只有一个权威的 `RunState`。
2. 运行过程通过追加式 Event Log 留痕。
3. Session Snapshot 是 Event Log 的可恢复投影，不是第二个事实来源。
4. 只有 Runtime 可以推进运行状态。
5. 所有可调用能力走同一个注册、校验、权限、执行、错误处理和事件记录管线。
6. 普通请求不强制经过独立的意图识别 LLM；真正需要多步骤时才生成 Plan。

### 1.2 当前仍明确不做

当前仍不实现：

- 旧项目 Runtime、AgentOrchestrator 和多 Agent 编排迁移；
- 数据库迁移和生产级知识运营；
- 生产级房源数据源和真实公开网页 Provider；
- 生产级 Memory 并发事务、迁移和运维；
- 流式响应；
- 多 Agent；
- urgency；
- 并行计划执行和 Workflow DSL。
- 多进程/多副本之间的完整 Run/Task 租约协调；
- 后台任务队列和无限期自主运行。

## 2. 分层结构

```text
API / Test Harness
        |
        v
Unified Runtime
  - owns RunState
  - owns loop and termination
  - owns event append and state reduction
        |
        +--> Complexity Gate
        +--> Request Understanding (optional, bounded)
        +--> Plan Compiler (only for real multi-step work)
        +--> Context Assembler
        +--> RunContextCompactor (bounded transcript projection)
        +--> LLM Adapter
        +--> Capability Registry
                    |
                    +--> Tool
                    +--> Workflow
                    +--> Bounded Agentic Task
```

Runtime 是唯一执行控制中心。上层组件只能返回结构化结果或执行建议，不能直接修改 `RunState`、追加规范 Event Log 或终止运行。

## 3. 三种权威状态对象

### 3.1 RunState

`RunState` 是当前 run 的唯一工作状态，表示运行在当前时刻的可计算事实，包括：

- run/session 标识；
- canonical messages；
- 当前意图和可选计划；
- 当前工具调用和预算；
- 当前运行状态；
- 最近一次错误或等待用户的信息；
- 已应用事件序号。

从契约上看，它可以由 Snapshot 恢复；active run 期间只能由 Runtime 通过 Reducer 推进。

当前实现边界取决于装配模式：`memory` 模式的 `RunState` 只存在于当前 Python 进程；HTTP 默认的 Redis Runtime 装配会在事件后保存 Snapshot，并在后续请求中按 `run_id` 恢复 `WAITING_USER` Run。`session_id` 仍只负责会话范围和活动 Run 索引，不等价于恢复某个 Run。

### 3.2 Event Log

`Event Log` 是一次运行的追加式事实记录。它记录“已经发生了什么”，而不是“接下来应该做什么”。事件具有顺序号、唯一 ID、版本和因果关联。

Event Log 是审计、恢复、测试回放和诊断依据。事件不能被修改或删除；修正只能追加新事件。

当前实现同时保留两种 Event Log：离线测试和 `memory` 运行模式使用进程内实现；HTTP 默认通过 `RENTALMIND_RUNTIME_PERSISTENCE=redis` 使用 Redis 追加式 Event Log。Redis 适配器按 `run_id + seq` 做乐观并发校验，事件序列不能被覆盖。

### 3.3 Session Snapshot

`Session Snapshot` 是从 Event Log 归约出来的状态快照，用于快速恢复，不承担独立业务语义。Snapshot 必须带有 `last_event_seq`，恢复时先加载快照，再重放其后的事件。

Snapshot 过期或损坏时，可以从 Event Log 重建。不能直接修改 Snapshot 来绕过事件记录。

当前实现提供内存和 Redis 两种 Snapshot Store。Runtime 每次事件归约后保存 Snapshot；恢复时先校验状态哈希，再从 `last_event_seq + 1` 重放 Event Log。Redis/Chroma 中的 Memory 数据仍不等价于 Runtime Event Log 或 Session Snapshot。

因此，服务形态取决于配置：`memory` 模式仍是单进程、非持久化 Runtime；HTTP 默认的 `redis` 模式可以跨进程重建 RunState，并恢复处于 `WAITING_USER` 的 active Run。正在执行中的 Run 如果进程重启，默认不会自动重放未知是否成功的工具调用。

### 3.4 权限和不变量

| 对象 | 可以做什么 | 不可以做什么 |
|---|---|---|
| Runtime | 接收组件结果、追加事件、调用 Reducer、推进状态、决定继续或结束 | 绕过 Capability Registry/ToolExecutor 执行能力 |
| Reducer | 将合法事件应用到 RunState/Snapshot | 自己产生业务决策或调用模型/工具 |
| Event Writer | 按序追加 Runtime 产生的事件 | 接受 Tool、Workflow 或 LLM 直接写入的事实 |
| Capability Registry | 登记、解析、查询和提供能力 Schema | 修改 RunState、执行 handler 或决定业务策略 |
| ToolExecutor / Policy | 对已解析 Tool 做参数校验、权限判断、超时执行和结果规范化 | 直接推进 RunState、写 Event Log 或决定下一轮模型 |
| Tool/Workflow | 读取调用上下文并返回结构化结果 | 直接修改 canonical state、写 Event Log、开启另一个 Agent Loop |
| LLM Adapter | 将 canonical messages 转换为 Provider 协议并返回模型结果 | 修改状态、执行工具 |
| Context Provider | 读取状态并返回 ContextBlock | 写入状态或追加事件 |
| RunContextCompactor | 在模型调用前生成 Summary + 最近消息投影 | 修改 canonical transcript、写长期 Memory、调用 Tool |

因此同一事实只能有一个写入路径：组件返回结果，Runtime 记录事件，Reducer 应用事件。

## 3.5 Context Provider 集合

Context 不是由一个写死的菜单函数决定，而是由注入到 ContextAssembler 的 Provider 集合按当前 Run 动态收集。阶段 2 不单独维护第二个 Provider 状态源；Provider 集合由 Assembler 统一持有和排序。

每个 Provider 必须声明：

```text
ContextProvider
  name
  priority
  token_budget
  supports(state_view) -> bool
  collect(state_view) -> ContextBlock
  sensitivity: public | private | restricted
```

Context Assembler 的职责是：

1. 根据只读状态视图询问 Provider 是否适用；
2. 按优先级和本轮 token budget 收集 ContextBlock；
3. 对重复、过期、冲突和敏感内容进行处理；
4. 生成本轮不可变的 `ContextSnapshot`；
5. 将 Snapshot 交给 LLM Adapter。

Provider 不得写入 RunState、修改 Event Log 或隐式触发 Tool。Provider 之间的优先级和冲突处理必须由 Assembler/Policy 统一决定，而不是由 Provider 互相调用。

### 3.6 RunContextCompactor

完整 `RunState.messages` 永远保留，但不保证完整 transcript 可以进入每一轮模型
上下文。`RunContextCompactor` 在接近模型窗口时生成 run-local 的
`RunContextProjection`：

```text
完整 RunState
  -> ContextAssembler 测量
  -> token threshold
  -> Summary + 最近消息 + 必要 Tool 配对
  -> ContextAssembler 最终 Snapshot
```

该投影只服务当前模型回合；它不能删除 canonical message、写 Event Log、直接
写四层 Memory 或创建第二个 Agent Loop。Run 终止后，`MemoryWriter` 才可以复用
该摘要并决定是否写入 Session Summary。

## 4. 统一 Runtime Loop

```text
创建 RunState
  -> 追加 RunCreated / UserMessageAdded
  -> 可选 Request Understanding
  -> 仅在需要时生成 Plan
  -> 组装模型上下文和能力目录
  -> 调用 LLM
  -> 记录 assistant message / ModelResponseReceived
  -> 如果是最终回答：完成
  -> 如果有 tool calls：统一校验和执行
  -> 将每个 ToolResult 作为协议正确的 message 回写
  -> 记录 ToolResultRecorded
  -> 检查预算、超时、失败和终止条件
  -> 继续下一轮 LLM 或结束
```

工具结果必须同时满足两点：

1. 进入 canonical transcript，且通过 LLM Adapter 转成当前模型 Provider 所需的合法消息结构；
2. 追加对应的 `ToolResultRecorded`（以及需要的工具生命周期事件）。

canonical transcript 中的工具调用关系必须使用稳定的 `tool_call_id` 关联：assistant 的 tool call 与对应的 tool result 一一匹配。OpenAI、Anthropic 等 Provider 的具体消息形状由 Adapter 映射，Runtime 不直接拼接 Provider 特有格式。

Runtime 的自主性边界如下：

```text
Runtime 固定：状态推进、能力权限、预算、事件和终止条件
模型自主：回答、调用哪个候选能力、调用顺序、是否询问和是否结束
Workflow 自主：仅在声明的 decision_points 内提出有限动作
Tool 固定：执行已声明的原子动作并返回结果
Policy 固定：允许或拒绝动作以及安全约束
```

模型可以在执行中提出新的 `call_capability` 或 `update_plan`，但每次都必须回到 Runtime 的 Registry、Policy、预算和事件管线；这保证自主性不会形成第二个隐式控制中心。

## 5. 请求理解和规划边界

### 5.1 普通请求

普通、清晰、单目标请求直接进入统一 Runtime。模型可以直接回答或调用已注册能力，不强制调用独立的意图识别 LLM。

阶段 4 的实际入口是一个保守的 `ComplexityClassifier`。它只识别多目标连接词、有序步骤和明显歧义信号，不负责领域分类、不选择 Tool，也不修改状态。简单请求只产生一次分类事件，然后直接进入主模型回合。

### 5.2 Request Understanding

仅在以下情况使用受约束的结构化理解：

- 存在多个独立目标；
- 目标之间有明显依赖；
- 缺少关键信息且需要区分候选解释；
- 需要在执行前进行明确的安全或权限判断。

该阶段不能调用业务工具、写长期记忆或直接推进运行，只能返回 `IntentSet`、实体、歧义和缺失信息。

阶段 4 提供两种实现：

- `RuleBasedRequestUnderstanding`：离线、确定性的基线，用于测试和无网络运行；
- `LLMRequestUnderstanding`：复用现有 LLM Adapter，最多发起一次无 Tool Schema 的结构化 JSON 调用，解析失败即报告理解失败，不会开启第二个执行循环。

Runtime 默认使用离线基线；应用可以显式注入 LLM 版本。理解结果进入 `RunState.intent_set`，并由 `UnderstandingProvider` 以 advisory system message 形式提供给后续主模型。它是可验证的假设，不是 Tool 指令，也不能覆盖用户原始消息。

### 5.3 Plan Compiler

`Plan Compiler` 只处理真正需要多步骤计划的请求。它输出结构化步骤、依赖、输入、输出和完成条件。单目标请求不生成无意义的 plan。

Plan 不是第二个执行中心：

- Runtime 决定是否调用 Plan Compiler；
- Runtime 校验和执行 Plan；
- Runtime 可以在结果到达后记录计划更新；
- Plan Compiler 不能直接调用 Tool 或终止 run。

### 5.4 Urgency

阶段 0 不实现 `urgency`。如果后续重新引入，必须先定义可验证的 Policy 行为，例如：

- 允许的最大等待时间；
- Tool 超时时间或重试次数；
- 是否需要人工确认/升级；
- 是否允许执行某类外部副作用。

在没有对应 Policy 行为之前，不保留只用于排序或提示的 urgency 字段。

## 6. Tool 与 Workflow 边界

### Tool

Tool 是可以独立调用的原子能力，具有明确的输入 Schema、输出 Schema、权限、超时、重试和副作用声明。Tool 不拥有对话循环，也不决定下一步动作。

### Workflow

Workflow 是有明确输入、输出、验收标准和失败语义的领域流程。Workflow 可以包含必要的、受约束的单次 LLM 调用，但不能创建另一套 Agent Loop、独立维护消息历史或直接写 Event Log。

Workflow 可以是固定流程，也可以包含受约束的决策节点。具体工具不应在业务代码中形成绕过 Registry 的直连调用；能力选择必须经过统一 Registry 和 Runtime 管线。

### 统一能力管线

```text
resolve capability
  -> validate arguments
  -> check permission/policy
  -> start event
  -> execute with timeout/budget
  -> normalize result/error
  -> finish event
  -> append protocol-correct result message
```

## 7. MVP 范围

MVP 只验证运行时契约，不验证租赁业务：

- 一个 Runtime；
- 一个 RunState；
- 一个 Fake LLM 和一个 DeepSeek Adapter；
- 一个统一 Capability Registry（Tool 兼容入口）；
- 一个测试 Tool；
- 一个主循环；
- Tool 结果正确返回下一轮模型；
- 模型根据 Tool 结果生成最终回答；
- 覆盖 Tool 失败、非法参数、超预算和最大循环次数。

这是阶段 1 MVP 的历史范围；阶段 7 在其上增加领域 Intent、Plan Compiler 和计划上下文，阶段 8A 增加房源推荐和当前会话决策 Tool，阶段 8B 增加比较、风险、看房清单和合同审查 Workflow 适配器，阶段 8C 增加知识 RAG、公开证据核验接口、纠纷摘要和 Redis 决策状态，阶段 10 增加有界租房 Adaptive Workflow 和可跨 Run 恢复的 Agentic Task。项目仍不包含 Workflow DSL、并行计划执行或多 Agent。

## 8. 阶段 0 验收原则

阶段 0 结束时，四份契约文档必须对以下问题给出同一答案：

1. 谁拥有状态？Runtime。
2. 谁记录事实？Runtime 通过 Event Writer。
3. 谁应用事实？Reducer。
4. 工具结果在哪里？canonical messages 和 Event Log 两处，且由同一次 Runtime 事务性推进。
5. 谁决定继续？Runtime，根据模型结果、预算、Policy 和终止条件。
6. 谁执行能力？Runtime 通过 Capability Registry 解析，再交给 ToolExecutor/Policy 执行。
7. 什么时候需要 Plan？只有真正的多步骤任务。
8. 阶段 0 是否实现业务？不实现。

## 9. 尚未实现但不阻塞契约的决策

以下事项没有改变阶段 0 的边界，或仍属于后续增强：

1. 具体 LLM Provider 的 canonical message Adapter 细节；本阶段只冻结 tool call/result 的关联规则。
2. 判断请求是否需要 Request Understanding 的复杂度策略和阈值；本阶段只冻结“普通单目标请求不强制调用”的原则。
3. 后续是否支持并行 Tool Call；MVP 可以顺序执行，若增加并行，仍必须遵守同一预算、事件和消息关联契约。

Event Log 与 Snapshot 的第一版实现已经确定：HTTP 默认使用 Redis，离线测试使用内存实现；具体 Redis 集群、高可用和异步客户端优化仍属于部署增强。

这些是实现选择，不是组件职责冲突。阶段 0 当前没有未解决的架构级阻塞冲突。

## 10. 阶段 2 的具体落地

阶段 2 只把“能力如何被发现”和“本轮上下文如何组装”从概念变成可测试的基础设施，不改变 Runtime 是唯一执行中心的原则。

### 10.1 Capability Registry

`src/rentalmind/capabilities/` 是唯一的能力元数据入口：

- `CapabilitySpec` 描述名称、版本、类型、Schema、标签、作用域、副作用、超时和启用状态；
- `ToolSpec` 在此元数据外壳上增加本地 `handler`，因此旧的 Tool 调用仍走同一个 Registry；
- `CapabilityRegistry.resolve()` 负责按名称/版本解析；`query()` 负责按类型、标签、作用域和副作用返回候选；
- `tools.registry.ToolRegistry` 只是兼容导入名，不再维护第二份注册表；
- Agentic Task 可以通过统一注册表发现，但其任务状态和执行动作必须由 Runtime 接受、校验和记录，不会被伪装成绕过 Runtime 的 Tool。

### 10.2 Context Provider

`src/rentalmind/context/` 将上下文来源拆成可组合 Provider：

- `TranscriptProvider` 提供 canonical messages；
- `CapabilityCatalogProvider` 提供当前可执行 Tool 的模型 Schema；
- `ContextAssembler` 按 priority 排序，调用 `supports/collect`，应用单 Provider 和全局 token budget，并生成不可变的 `ContextSnapshot`；
- Provider 只能读取 `RunState` 和 Registry，不能改状态、写事件或触发 Tool；
- Runtime 每轮创建 Snapshot，并记录 Provider 名称、被省略 Provider 和估算 token 数。

### 10.3 阶段 3 的 LLM 接入

阶段 3 在 Runtime 和真实模型 Provider 之间增加了明确的 Adapter 边界：

```text
canonical messages + ContextSnapshot
  -> DeepSeekAnthropicAdapter
  -> DeepSeek Anthropic-compatible /v1/messages
  -> ModelResponse(AgentAction)
  -> Runtime 校验和执行
```

Adapter 负责格式转换、HTTP、超时和响应解析，但不能修改 RunState、执行 Tool 或追加 Event。API Key 只从环境变量/`.env` 读取，不进入消息、事件或错误输出。

### 10.4 阶段 4 的请求理解落地

阶段 4 在 Runtime 初始化用户消息后增加：

```text
original user message
  -> ComplexityClassifier
  -> RequestComplexityClassified
  -> (only when needed) RequestUnderstanding
  -> RequestUnderstandingCompleted(IntentSet)
  -> UnderstandingProvider
  -> main model turn
```

### 10.5 阶段 11 的 MCP 外部能力

MCP 不是新的业务能力类型，而是远程 Tool 的来源。`MCPManager` 在 API 启动时按配置连接高德 MCP，`MCPClient` 完成握手和 `tools/list`，`MCPToolAdapter` 把发现结果转换为带 `source=mcp` 的 `ToolSpec`。之后远程工具和本地工具完全复用同一条 Registry、Schema、Policy、预算、ToolResult 和事件管线。

MCP Server 不拥有 RunState、TaskState 或 Runtime Loop。MCP 不可用时默认降级为 unavailable；只有显式配置 required 才阻止启动。

理解调用最多发生一次，且不能暴露 Tool Schema。它只返回 `IntentSet`，不能创建 Plan、选择 Tool、写 Memory 或改变运行状态。Runtime 将合法结果通过事件交给 Reducer，之后主模型仍然可以验证、忽略或询问用户。

### 10.5 阶段 4 明确没有加入的内容

阶段 4 没有加入 Plan Compiler、urgency、领域 Workflow、数据库、长期记忆或多 Agent。它只增加了复杂度门控和有界请求理解，而不是增加新的控制中心。

## 11. 阶段 5B 的 Memory 边界

阶段 5A 冻结了 Memory 的 provider-neutral 契约和数据模型。阶段 5B 在不改变这些边界的前提下，增加四个只读 Store、查询策略、MemoryReader 和 Runtime 的一次性读取链路。

```text
Memory
  ├── Working Memory  -> 当前会话近期消息
  ├── Summary Memory  -> 当前会话压缩摘要
  ├── User Profile    -> 跨会话稳定偏好
  └── Episodic Memory -> 历史决策和历史事件
```

Working/Summary 默认由 Redis 适配器承载，Profile/Episodic 默认由 Chroma 适配器承载。上层只依赖 `MemoryReader`、`MemoryWriter`、`MemoryQueryPolicy` 和四个 Store Protocol，不直接导入 Redis/Chroma SDK。

Memory 的所有权边界如下：

- Runtime 决定何时读取和写入 Memory；
- MemoryQueryPolicy 决定允许读取哪些层和哪些范围；
- MemoryReader 读取并返回不可变 `MemoryReadResult`；
- Context Provider 只将读取结果转换为 ContextBlock；
- MemoryWriter 处理 Run 结束后的派生记忆写入；
- Memory 不能直接修改 RunState 或规范 Event Log；
- Summary 不自动升级为 Episodic；
- Profile/Episodic 与当前 RunState 冲突时，以当前 RunState 和用户原话为准。

阶段 5A 新增 `RunState.user_id` 仅用于建立用户级记忆范围；阶段 5B 读取出的四层 Memory 内容不会复制进 RunState，也不会成为第二个状态源。

## 12. 阶段 5C 的 Memory 写入边界

阶段 5C 在 Runtime 的终止路径上增加一次 `MemoryWriter` 调用。写入器只接收 `MemoryWriteRequest`，返回 `MemoryWriteResult`，不拥有 Event Log，也不创建第二个 Agent Loop。

```text
Run terminal state
  -> MemoryWriteRequest
  -> Working append
  -> SummaryCompactor / Summary upsert / Working trim
  -> CandidateExtractor / Consolidator
  -> Profile upsert / Episodic add
  -> MemoryWriteResult
  -> Runtime Memory events
```

默认实现是确定性的、可替换的 MVP：摘要器负责有界摘要，提取器只识别明确的稳定偏好和决策，合并器负责置信度与去重。失败按 Memory 层降级，不改变已经产生的业务回答。

## 13. 阶段 5D 的真实基础设施集成

阶段 5D 不新增第二套 Memory 事实来源，也不修改现有 Docker 容器。Python 进程复用：

```text
host process -> 127.0.0.1:16379 -> rentalmind-redis:6379
host process -> 127.0.0.1:18001 -> rentalmind-chromadb:8000
```

隔离规则：

- Redis key 必须带 `MEMORY_NAMESPACE` 前缀；默认阶段 5D 验收使用 `rentalmindpy_it`；
- Profile/Episodic 使用 `CHROMA_PROFILE_COLLECTION` 和 `CHROMA_EPISODIC_COLLECTION` 指定的独立 collection；
- 阶段 8C 的领域知识使用 `CHROMA_KNOWLEDGE_COLLECTION` 独立 collection，不与 Profile/Episodic 混用；
- 不读取或写入旧的 `user_profile`、`episodic` 等业务 collection；
- 集成脚本使用唯一用户、会话和事件 ID，并在结束时删除测试记录；
- 容器内部部署 Python 时改用 `redis:6379` 与 `chromadb:8000`，宿主机运行时使用已映射端口。

现有 Chroma 容器为 0.5.x。阶段 5D 的初始 smoke 使用一维中性向量验证了持久化、隔离、过滤和 Runtime 读写闭环；阶段 5E 已将 v2 collection 改为由 `EmbeddingProvider` 提供固定维度向量。替换 provider 不改变 Memory、Runtime 或 Tool 契约。

## 14. 阶段 5E 的语义检索边界

阶段 5E 将 Chroma 的向量生成从存储适配器中分离为 `EmbeddingProvider`：

```text
Memory text
  -> EmbeddingProvider
  -> validated vector
  -> versioned Chroma collection
  -> query embedding + mandatory user/session filter
  -> EpisodicEvent
```

支持三类 provider：

- `hash`：无模型、确定性的 lexical vector，只用于离线/集成测试；
- `sentence_transformers`：可加载本地 BGE 等模型目录；
- `openai_compatible`：显式配置 `/embeddings` HTTP 服务。

DeepSeek Chat endpoint 不被自动当作 Embedding endpoint。未配置 Embedding 服务时，Runtime 不会偷偷发起额外模型调用；Memory 仅使用明确配置的 provider。

Profile 仍使用 `user_id` 精确读取；只有 Episodic 在 policy 允许的 scope 内使用 query embedding 检索。所有向量写入都记录 provider、model、version 和 dimension metadata。旧的一维 collection 不升级覆盖，5E 使用 v2 collection 处理维度迁移。

## 15. 阶段 7 的实际实现边界

阶段 7 的领域理解器将租房用户目标映射为版本化 `IntentSet`；只有多目标、有序步骤或显式依赖才进入 `DeterministicPlanCompiler`。Compiler 只生成候选能力和完成条件，`PlanValidator` 检查依赖图和 Registry 引用，之后由 Runtime 通过 `PlanCreated` 接受。

计划通过 `PlanningProvider` 作为 advisory context 提供给主模型。模型仍然可以选择调用、询问用户或直接结束；Runtime 继续负责 Registry、Policy、预算、Tool Result 回写和终止。工具成功或不可重试失败时，Runtime 通过 `PlanUpdated` 更新步骤状态，但不会让计划对象自行调用下一个能力。

