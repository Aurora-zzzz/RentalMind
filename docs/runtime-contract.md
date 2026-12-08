# Runtime Contract

**状态：阶段 11 已接入 HTTP Agent、任务续接、Adaptive Workflow、有界 Agentic Task 和可选 MCP Tool，同时保留统一 Runtime 和 Memory 边界**

本文件定义一次 Agent Run 的状态结构、状态转移、模型回合、工具回合、预算和终止行为。它不定义 Python 类的具体实现，只定义实现必须遵守的契约。

## 1. 术语

- **Run**：一次从用户输入开始、以完成/等待/失败/终止结束的执行。
- **RunState**：当前 Run 的唯一工作状态。
- **canonical message**：Runtime 内部唯一的对话消息表示，不包含 Provider 特有差异。
- **Event**：已经发生的事实。
- **Tool call**：模型请求调用某个已注册能力的结构化请求。
- **turn**：一次模型响应及其直接处理过程。

## 1.1 AgentAction 契约

模型回合不能只返回模糊的“下一步”，必须被 Runtime 解析为以下一种结构化动作：

```text
AgentAction
  type: final_answer
      | call_capability
      | ask_user
      | update_plan
      | retry
      | update_task
      | stop

  target_capability?
  tool_call_id?
  arguments?
  question?
  plan_patch?
  task_patch?
  reason?
```

动作的控制权属于 Runtime：

- `final_answer`：校验最终消息后完成 Run；
- `call_capability`：必须进入 Capability Registry 和统一调用管线；
- `ask_user`：追加等待用户事件并暂停 Run；
- `update_plan`：校验 Plan Patch 后追加 `PlanUpdated`，不能直接修改 RunState；
- `update_task`：校验当前 Agentic Task 的约束 Patch 后追加任务事件，不能直接修改 TaskState；
- `retry`：只能对可重试失败使用，并消耗重试预算；
- `stop`：必须带有稳定的终止原因并产生终止事件。

模型、Tool、Workflow 和 Agentic Task 都不能直接调用这些动作改变状态。它们只能返回候选结果，由 Runtime 校验后接受或拒绝。

## 2. RunState 契约

```text
RunState
  identity:
    run_id
    session_id
    user_id                  # 阶段 5A 默认 anonymous，后续用于用户级 Memory scope

  input:
    original_user_message
    attachments[]            # 阶段 0 只保留元数据，不处理文件

  transcript:
    messages[]               # canonical messages，按顺序排列

  understanding:
    complexity_class?       # simple | multi_intent | multi_step | ambiguous
    complexity_reasons[]
    intent_set?              # 可选，仅在需要时存在
    ambiguities[]
    missing_information[]

  planning:
    plan?                    # 仅多步骤任务存在
    current_step_id?

  execution:
    status
    iteration_count
    tool_call_count
    failed_tool_call_count
    active_tool_call_ids[]
    last_error?
    waiting_for_user_reason?

  limits:
    max_iterations
    max_tool_calls
    max_failed_tool_calls
    max_retries_per_tool
    run_deadline
    default_tool_timeout

  events:
    last_event_seq
    event_count
```

### 2.1 状态所有权

`RunState` 只能由 Runtime 通过 Reducer 应用 Event 来更新。以下组件不得直接修改它：

- LLM Adapter；
- Request Understanding；
- Plan Compiler；
- Tool；
- Workflow；
- Context Provider；
- API 层。

组件只能返回结构化结果，Runtime 决定是否将结果转成 Event 并应用。

### 2.2 状态不变量

1. `messages` 只能通过 `UserMessageAppended`、`AssistantResponseRecorded` 或 `ToolResultRecorded` 等合法事件新增。
2. 每个 assistant tool call 必须有唯一 `tool_call_id`。
3. 每个成功、失败或拒绝的 tool call 都必须有对应的 tool result message，除非 Runtime 在模型调用前就拒绝了整个 Run。
4. `tool_call_count` 只统计实际进入 Capability Registry/ToolExecutor 执行管线的调用；模型生成但因预算预检查而未执行的调用记录为拒绝事件。
5. `iteration_count` 每完成一次模型响应处理后递增，不能由 Tool 自行修改。
6. `status` 只能沿合法状态转移改变。
7. `last_event_seq` 必须单调递增。

### 2.3 当前运行时持久化边界

当前实现提供内存和 Redis 两种持久化模式：

- `memory` 模式只保留当前进程的 Event Log/Snapshot，适合离线测试；
- HTTP 默认使用 Redis Event Store、Snapshot Store、活动 Run 索引和 Run 锁；
- `session_id` 仍然只是会话范围标识，真正恢复某个 Run 必须携带 `run_id`；
- Redis/Chroma Memory 仍不能替代 Runtime Event Log，因为它们不保存完整状态转移、canonical messages 和工具调用顺序；
- Event Store 通过 `expected_seq` 防止多个请求覆盖同一 Run 的事件序列。

`Runtime.resume()` 只允许恢复 `WAITING_USER`。进程重启时处于 `RUNNING` 的 Run 可能存在尚未确认的工具副作用，因此默认不自动重放；后续需要工具幂等键后才能扩展为安全的中断 Run 恢复。无论使用哪种存储，Event 仍由 Runtime 统一追加，RunState 仍由 Reducer 根据事件推进。

HTTP Runtime 启动时会扫描可见的持久化 Run；对上次进程遗留的 `RUNNING` Run 追加 `RunTerminated(reason=process_restart_recovery)`，不会重新执行未知结果的 Tool。`WAITING_USER` Run 不会被关闭，仍可由 `run_id` 继续。

## 2.3 IntentSet 与 Plan Schema

### IntentSet

Request Understanding（如果被 Runtime 触发）必须输出可版本化的结构：

```text
IntentSet
  schema_version
  intents[]:
    intent_id
    type
    entities: object
    required_inputs[]
    confidence: 0..1
  relations[]:
    from_intent_id
    to_intent_id
    relation: independent | depends_on | conflicts_with
  ambiguities[]
  missing_information[]
```

`IntentSet` 描述用户目标，不决定具体 Tool，也不等于执行计划。

阶段 4 的 `IntentSet` 是版本化的、可验证的假设。Runtime 接受后将其保存到 `RunState.intent_set`；它不会被当作新的用户消息，也不会覆盖原始消息。主模型通过 Context Provider 看到它时，必须把它当作 advisory context，必要时可以忽略或向用户确认。

### Plan

Plan Compiler 只有在 Runtime 判断任务需要多步骤时才生成 Plan：

```text
Plan
  plan_id
  version
  objective
  steps[]:
    step_id
    objective
    input_requirements[]
    candidate_capabilities[]
    dependencies[]
    completion_condition
    status: pending | ready | running | completed | blocked | skipped
  global_constraints[]
  completion_condition
```

Plan Step 只声明目标、候选能力和完成条件，不直接持有 Tool 实例。Runtime 在执行时通过 Registry 解析具体能力。

Plan 更新必须是显式的 `Plan Patch`，包含原因、基于的工具结果或用户输入，以及递增后的 Plan 版本。

## 3. Run 状态

```text
CREATED
  -> RUNNING
  -> WAITING_USER
  -> COMPLETED
  -> FAILED
  -> TERMINATED
```

允许的主要转移：

| 当前状态 | 触发条件 | 下一状态 |
|---|---|---|
| CREATED | 初始事件已记录 | RUNNING |
| RUNNING | 缺少用户信息 | WAITING_USER |
| RUNNING | 模型给出最终回答 | COMPLETED |
| RUNNING | 可恢复工具失败且仍有预算 | RUNNING |
| RUNNING | 不可恢复错误 | FAILED |
| RUNNING | 超预算、超时、达到循环上限或策略终止 | TERMINATED |
| WAITING_USER | 收到用户补充输入并恢复 | RUNNING |
| COMPLETED / FAILED / TERMINATED | 任何新输入 | 新建 Run，不修改已结束 Run |

## 4. Runtime 主循环

### 4.1 初始化

1. 生成 `run_id`。
2. 创建 `RunState(status=CREATED)`。
3. 追加 `RunCreated`。
4. 追加用户消息事件，并把 canonical user message 放入 transcript。
5. 将状态推进为 `RUNNING`。

### 4.2 请求理解和计划

Runtime 先运行一个不调用模型的复杂度门控，再决定是否执行 Request Understanding：

- 普通单目标请求：跳过独立理解调用，直接进入模型回合；
- 多目标、明显依赖、关键歧义或需要执行前安全判断：调用受约束的 Request Understanding；
- 只有真正需要多步骤计划时才调用 Plan Compiler。

复杂度门控只返回 `ComplexityDecision`，不能选择 Tool。Request Understanding 最多执行一次，只能返回通过 Schema 校验的 `IntentSet`；它不能调用 Tool、写长期记忆或改变状态。Runtime 负责记录 `RequestComplexityClassified`、理解生命周期事件，并通过 `RequestUnderstandingCompleted` 应用结果。

阶段 4 的默认理解器是离线规则实现，保证测试和无网络运行确定；应用可显式注入复用既有 LLM Adapter 的一次性 JSON 理解器。无论使用哪种实现，都不能创建第二个 Runtime 或 Agent Loop。

Runtime 不能因为存在 `IntentSet` 就强制创建 Plan。只有当 IntentSet 中存在多个需要执行的目标、依赖关系、长流程步骤或明确的执行顺序要求时，才允许创建 Plan。

### 4.3 模型回合

每轮模型调用前：

1. 检查 Run 是否仍为 `RUNNING`。
2. 检查 `iteration_count < max_iterations`。
3. 检查 run deadline。
4. 通过 Context Assembler 生成完整的测量上下文。
5. 如果接近模型上下文预算，Runtime 调用 `RunContextCompactor` 生成
   `RunContextProjection`，再重新组装本轮上下文。
6. 从 Capability Registry 获取当前可用能力的 Schema。
7. 生成不可变的 ContextSnapshot，并记录 `ContextSnapshotCreated`。
8. 将 canonical messages 和 ContextSnapshot 交给 LLM Adapter。

模型响应必须被解析为以下两种之一：

```text
FinalResponse(content)
ToolCallResponse(tool_calls[])
StructuredActionResponse(action: AgentAction)
```

Provider Adapter 必须将 Provider 响应转换为合法的 canonical `AgentAction` 或工具调用集合；无法解析时进入 `FAILED`，不得猜测模型意图。Runtime 决定是否接受该动作以及是否继续运行。

阶段 1 的 MVP 限制是：每个模型回合最多接受一个 Tool Call，并按顺序执行。多 Tool Call、并行执行和批量结果回写属于后续阶段；这不改变未来 `tool_calls[]` 的 canonical 协议。

模型响应被接受后：

1. 追加 `ModelTurnStarted` 和 `AssistantResponseRecorded` 等事件；
2. 将 assistant message 写入 transcript；
3. 将解析后的 `AgentAction` 记录为 `RuntimeDecisionRecorded`；
4. 如果动作是 `final_answer`，运行完成；
5. 如果动作是 `call_capability`，进入工具处理阶段；
6. 如果动作是 `ask_user`、`update_plan`、`retry` 或 `stop`，按对应契约处理。

### 4.4 工具处理阶段

每个 tool call 按以下顺序处理：

1. 检查调用 ID 是否唯一且完整。
2. 检查总工具调用预算和失败调用预算。
3. 通过 Capability Registry 解析能力，再交给 ToolExecutor 做校验和执行。
4. 校验参数 Schema。
5. 执行权限和 Policy 检查。
6. 记录 `ToolCallRequested`。
7. 在独立 timeout 下执行。
8. 将结果规范化为 canonical `ToolResult`。
9. 记录成功、失败或拒绝事件。
10. 追加与原 `tool_call_id` 对应的工具结果 message。

工具结果必须进入模型协议需要的 messages：

```text
canonical assistant message:
  tool_calls: [{id, name, arguments}]

canonical tool result message:
  tool_call_id: id
  name: name
  status: success | error | rejected
  content: structured result
```

OpenAI、Anthropic 等 Provider 的 role/content 细节由 LLM Adapter 转换。Runtime 不直接假设某个 Provider 的私有消息格式。

### 4.5 继续或结束

工具结果写入 transcript 和 Event Log 后：

- 若工具结果要求用户补充信息：状态改为 `WAITING_USER`；
- 若预算、deadline 或最大循环次数已达到：状态改为 `TERMINATED`；
- 若发生不可恢复错误：状态改为 `FAILED`；
- 否则回到下一轮模型调用。

### 4.6 自主决策与能力选择

Runtime 在每轮模型调用前提供当前允许的能力目录。模型可以选择一个已注册能力，但选择结果仍必须经过：

```text
模型提出 call_capability
  -> Registry 解析候选能力
  -> Schema 校验
  -> Policy 过滤
  -> Runtime 接受具体能力
  -> 统一 Tool/Workflow 管线
```

模型可以决定是否调用、调用顺序、是否追加调用、是否询问用户或结束；模型不能调用目录外的能力，也不能绕过预算和 Policy。Workflow 可以在其声明的决策节点提出候选能力，但最终仍由 Runtime 接受和执行。

模型必须根据工具结果生成最终回答；Runtime 不额外调用隐藏的 Response Composer LLM。

### 4.7 阶段 2/3 的实际上下文和能力流程

当前 Python 实现将每一轮模型调用前的固定步骤落地为：

```text
RunState
  -> ContextAssembler
  -> Context Provider 按优先级收集 ContextBlock
  -> 应用 Provider/全局 token budget
  -> ContextSnapshot(messages, tool_schemas, providers, omissions, budget)
  -> CapabilityCandidatesResolved
  -> ModelTurnStarted
  -> Fake/DeepSeek LLM Adapter
```

`ContextSnapshot` 是本轮只读输入，不是另一份状态。当前内置 Provider 为 `transcript` 和 `capability_catalog`。如果预算不足，低优先级 Provider 被省略，并在 Snapshot 和 `ContextSnapshotCreated` 中记录；Runtime 不会悄悄使用未进入 Snapshot 的能力。

### 4.7.1 RunContextCompactor 上下文边界

`RunState.messages` 和 Event Log 保存完整 canonical transcript，但完整 transcript
不保证每一轮都能放进模型上下文。启用 `RunContextCompactor` 后，每轮模型调用前先做
一次完整上下文测量：

```text
完整 RunState transcript
  -> ContextAssembler(measurement)
  -> soft/hard token threshold
  -> RunContextCompactor（必要时一次受约束摘要调用）
  -> RunContextProjection(summary + recent tail)
  -> ContextAssembler(final snapshot)
  -> LLM
```

Compactor 只返回本轮上下文投影，不能修改 `RunState.messages`、Event Log、Tool
结果或四层长期 Memory。旧的完整工具调用和结果可以从本轮投影移除，但必须整体
归并到摘要；未完成的 assistant tool call 与 tool result 不能拆开。

上下文预算必须为模型输出和安全余量预留空间。超限时的降级顺序是：

1. 摘要旧的已完成对话；
2. 压缩或引用大 Tool Result；
3. 减少可选 Memory/RAG/能力目录；
4. 仍然超限时追加 `ContextBudgetExceeded` 并由 Runtime 终止或等待用户。

`RunContextCompactor` 生成的 rolling summary 是当前 Run 的可重建投影，不能直接
写入 Redis Summary Store。Run 结束后仍由 `MemoryWriter` 审核并决定是否写入
四层 Memory 的 Session Summary。摘要失败时使用确定性裁剪，并记录
`ContextCompactionFailed`，不能静默丢弃当前用户消息或核心 Run 状态。

模型选择能力后，Runtime 先调用 `CapabilityRegistry.resolve()`，追加 `CapabilitySelectionRecorded`，再进入既有的参数校验、Policy、执行和工具结果回写流程。阶段 3 仍限制每个模型回合最多一个 Tool Call。

Capability Registry 与 Tool Registry 的关系是兼容迁移关系：实际存储只有一份 `_capabilities`，`ToolRegistry` 只是 `CapabilityRegistry` 的旧名称别名，避免出现两个事实来源。

### 4.8 LLM Adapter 边界

Runtime 将 canonical messages 和 ContextSnapshot 交给 `LLMClient`。DeepSeek Adapter 负责把它们转换为 Anthropic-compatible 请求，并将 Provider response 转换为 `ModelResponse(AgentAction)`。Runtime 不读取 Provider 私有 JSON，也不允许 Adapter 执行 Tool、修改 RunState 或追加 Event。

## 5. 预算、超时和终止

### 5.1 必备预算

每个 Run 必须拥有以下可观测限制：

```text
max_iterations          最大模型回合数
max_tool_calls          最大实际工具调用数
max_failed_tool_calls   最大失败/拒绝工具调用数
max_retries_per_tool   同一工具调用的最大重试次数
run_deadline            整个 Run 的绝对截止时间
default_tool_timeout    工具默认超时时间
```

MVP 可以使用固定默认值，但所有值必须在 RunState 中可见并参与判断。

### 5.2 终止条件

Run 在以下情况之一发生时必须停止继续调用模型或工具：

- 模型给出合法最终回答；
- 达到 `max_iterations`；
- 达到 `max_tool_calls`；
- 达到失败调用或重试上限；
- 到达 run deadline；
- Policy 明确终止；
- LLM 协议响应不可解析；
- 运行状态已进入 `COMPLETED`、`FAILED` 或 `TERMINATED`。

终止必须有对应事件和可诊断原因，不能静默退出。

### 5.3 工具失败

- 参数非法：不执行工具，记录拒绝事件，向模型返回结构化 error tool result；若仍有预算，允许模型修正。
- 权限拒绝：不执行工具，记录拒绝事件；是否允许模型改用其他能力由 Policy 决定。
- 超时：记录 timeout 事件，返回可识别的失败结果；仅在允许重试且仍有预算时重试。
- 临时错误：最多按 `max_retries_per_tool` 重试。
- 永久错误：不重试，返回失败结果；Runtime 决定继续、等待用户或失败。
- 达到预算：不执行新的调用，记录 `BudgetExceeded` 并终止。

## 6. Runtime 输出

```text
RunResult
  run_id
  status: completed | waiting_user | failed | terminated
  final_message?
  waiting_reason?
  error?
  usage:
    iterations
    tool_calls
    failures
  last_event_seq
```

只有 `COMPLETED` 才必须包含最终回答。`WAITING_USER` 必须包含可直接展示给用户的补充信息请求。`FAILED` 和 `TERMINATED` 必须包含稳定的错误类别和诊断原因。

## 7. MVP Fake LLM 契约

Fake LLM 不是业务实现，而是验证 Runtime 的确定性测试替身。至少支持两种脚本：

1. 第一轮返回一个合法 Tool Call，第二轮在收到对应 Tool Result 后返回最终回答。
2. 返回非法参数、重复调用、持续调用或错误格式，用于验证 Runtime 的拒绝、预算和最大循环次数。

Fake LLM 不直接读取或修改 RunState，只接收 Runtime 提供的 canonical messages 和能力 Schema。

## 8. Memory 生命周期边界（阶段 5B/5C）

阶段 5A 冻结 Memory 的接口和数据模型，阶段 5B 实现读取，阶段 5C 实现写入。完整生命周期是：

```text
RunState 创建并完成请求理解
  -> Runtime 按 user_id/session_id 生成 MemoryQuery
  -> MemoryReader 返回一次不可变 MemoryReadResult
  -> Context Provider 将结果交给 ContextAssembler
  -> 后续模型轮次复用同一读取结果
  -> Run 结束后生成 MemoryWriteRequest
  -> MemoryWriter 返回 MemoryWriteResult
  -> Runtime 追加 MemoryWriteCompleted/Failed 及层级审计事件
```

具体约束：

1. Memory 读取不是第二个 Agent Loop，也不能调用 Tool。
2. Memory Provider 不能直接访问 Runtime 的 Event Log。
3. Memory 写入在 Run 的主执行链结束阶段发生，不参与工具决策，也不会再次调用 Runtime。
4. Memory 读取或写入失败不能覆盖已经生成的业务回答。
5. Memory 内容不复制进 canonical transcript；只有其读取/写入状态以事件元数据留痕。
6. 当前 RunState 和用户当前消息优先于所有历史 Memory。

阶段 5C 的写入顺序是：先追加 Working；达到压缩阈值后先生成并成功写入 Summary，再裁剪 Working；只有已完成 Run 才允许 Profile/Episodic 候选提取。任一层失败只影响该层并进入 `MemoryWriteFailed` 或部分状态，不覆盖业务结果。

`user_id` 是 Run 的身份范围，不表示 Profile 内容已经进入 RunState。阶段 5A 默认使用 `anonymous` 兼容现有调用方；真实应用必须传入稳定的用户标识。

## 9. 阶段 5D 运行时集成验收

阶段 5D 的 `scripts/check_memory_integration.py` 是运行时边界的黑盒验收，不改变主循环：

1. 用专用 namespace 创建 Working/Summary Redis store；
2. 用专用 collection 创建 Profile/Episodic Chroma store；
3. 验证四层数据可以写入并按用户/会话边界读回；
4. 使用真实 `Runtime` 执行一次请求，验证 Run 结束后的 Profile 候选写入；
5. 删除本次生成的唯一记录，保留容器、volume 和旧业务数据。

如果 Memory 服务不可用，Runtime 的业务回答仍按 5B/5C 契约返回，Memory 只记录失败事件。宿主机执行脚本需要端口映射；容器内执行则将配置切换为 Docker 服务名。该脚本不负责启动、停止、迁移或清空任何容器。

## 10. 阶段 5E 的语义 Memory 运行时边界

Embedding 发生在 Memory Store 内部，不改变 Runtime 的模型回合：

```text
Runtime -> MemoryReader -> Policy -> EpisodicStore
                              -> EmbeddingProvider
                              -> Chroma query_embeddings
                              -> MemoryReadResult
```

Runtime 不知道向量维度、模型名称或 Chroma 查询参数。EmbeddingProvider 也不能调用 Tool、写 Event Log 或创建新的模型循环。Embedding/Chroma 失败时，`DefaultMemoryReader` 将 Episodic 标记为 `unavailable` 或 `partial`，主 Runtime 继续按既有契约生成回答。

阶段 5E 的真实验收脚本是 `scripts/check_memory_semantic.py`，验证：

1. 文档写入真实 v2 collection 时带有向量和 embedding metadata；
2. query text 会转换成 query embedding；
3. 返回结果仍受 `user_id` 边界约束；
4. 用户 A 不能召回用户 B 的相似事件；
5. 测试记录清理后不影响旧 collection。

## 11. 阶段 7 计划状态的实际实现

阶段 7 在上述契约上实现了 `RunState.plan` 和 `RunState.current_step_id`。Runtime 在 `RequestUnderstandingCompleted` 之后，只有在复杂度为多步骤、多意图或存在依赖时才调用 `PlanCompiler`；单目标请求不会创建 Plan。

计划通过 `PlanValidator` 检查后由 `PlanCreated` 事件进入 RunState，并由 `PlanningProvider` 作为只读 advisory context 提供给主模型。模型仍然通过普通 `AgentAction.call_capability` 选择能力。Tool 成功或不可重试失败时，Runtime 通过 `PlanUpdated` 更新对应步骤状态；计划本身不调用 Tool、不维护消息、不写 Event Log。

模型可以返回 `update_plan`，但 Runtime 只接受完整、版本递增且通过 Validator 的计划。非法计划会产生 `PlanCompilationFailed` 和 `RunFailed`，不会直接修改 RunState。

## 12. 阶段 10 HTTP 适配层、Adaptive Workflow 与 Agentic Task

HTTP 层是 Runtime 的进程边界，不是第二个 Agent。`/v1/chat` 没有 `run_id`、`task_id` 时创建新 Run，携带 `run_id` 时调用 `Runtime.resume()` 继续一个 `WAITING_USER` Run，携带 `task_id` 时创建新的 Run 并继续已有 Agentic Task；同一 `session_id` 可以共享 Memory，但 HTTP 层不自行维护另一份 RunState 或 TaskState。

Agentic Task 通过 TaskStore 保存长期目标、约束、候选引用、观察和反馈。Workflow 只提供边界内的选项，Runtime 仍然负责动作校验、Tool 调用、预算、事件和终止。当前服务支持单进程长期运行、Redis Run/Task 恢复和健康检查，但不承诺多副本之间的完整租约协调。外层 HTTP 超时只是传输边界；Runtime 会先尝试记录终止事件、关闭未完成 Tool Call 并完成 Memory 收尾。

