# Event Model

**状态：阶段 11 的 HTTP Agent、任务续接、Adaptive Workflow、领域理解、计划、本地/远程 Tool 和 Memory 均复用统一 Runtime 事件链**

本文件定义 Event Log 的格式、事件类型、顺序、归约和 Snapshot 规则。

## 1. 事件的职责

Event 表示已经发生的事实，例如“模型返回了一个或多个工具调用”或“工具因参数非法被拒绝”。Event 不表示命令，不要求接收方未来一定执行某件事。

Runtime 是规范事件的唯一写入协调者：组件返回结果，Runtime 校验结果并追加事件。Tool、Workflow、Agentic Task、LLM Adapter 和 Context Provider 不得直接写入 canonical Event Log。

## 2. Event Envelope

每个事件都必须包含以下字段：

```text
EventEnvelope
  event_id: str             # 全局唯一
  run_id: str
  session_id: str
  seq: int                  # run 内单调递增，从 1 开始
  type: str
  schema_version: int
  occurred_at: timestamp
  causation_id?: str        # 直接触发此事件的事件或动作
  correlation_id?: str      # 同一轮或同一工具调用的关联 ID
  payload: object
```

### 2.1 顺序规则

1. 同一个 Run 的 `seq` 严格递增且不能复用。
2. 事件追加成功后才可以被 Reducer 应用。
3. Event Payload 必须是可序列化、可版本化的结构化数据。
4. 不能用修改旧事件的方式修正事实。
5. 事件缺失或顺序不合法时，恢复必须失败并报告，而不是静默重排。

## 3. 事件类型

### 3.1 生命周期事件

#### `RunCreated`

表示 Run 被创建。

```text
payload:
  run_id
  session_id
  original_user_message
  user_id
  limits
```

#### `RunStarted`

表示初始化完成、Run 可以进入模型/工具循环。

#### `RunResumed`

表示一个处于 `WAITING_USER` 的 Run 已通过 `run_id` 恢复，状态从 `WAITING_USER` 重新进入 `RUNNING`。它不创建新的 Run，也不重新执行意图识别和计划编译。

#### `RunCompleted`

表示模型产生合法最终回答。

```text
payload:
  final_message_id
  final_content
```

#### `RunWaitingForUser`

表示当前执行缺少用户输入或确认。

```text
payload:
  reason
  requested_fields[]
```

#### `RunFailed`

表示不可恢复错误。

```text
payload:
  error_code
  message
  retryable: false
```

#### `RunTerminated`

表示因为预算、deadline、最大循环次数或 Policy 被终止。

```text
payload:
  reason_code
  message
  limits_observed
```

### 3.2 Message 事件

#### `UserMessageAppended`

表示用户消息进入 canonical transcript。

#### `AssistantResponseRecorded`

表示模型响应被 Runtime 接受并进入 canonical transcript。Payload 必须包含完整 assistant message，以及其中的 tool call IDs。

#### `ToolResultRecorded`

表示工具结果已经规范化并进入 canonical transcript。

```text
payload:
  tool_call_id
  tool_name
  status: success | error | rejected
  content
```

Reducer 应将它应用为与 assistant tool call 匹配的 canonical tool result message。该事件不能只记录日志而不更新 transcript。

### 3.3 理解和计划事件

#### `RequestComplexityClassified`

表示 Runtime 已用不调用模型的复杂度门控判断本次请求是否值得做结构化理解。Payload 至少包含：

```text
primary_class: simple | multi_intent | multi_step | ambiguous
needs_understanding: bool
reasons[]
signals[]
```

该事件是审计信息，不是意图事实。`simple` 请求不会因此产生额外的理解模型调用。

#### `RequestUnderstandingStarted`

表示 Runtime 开始一次有界的结构化理解调用。一次 Run 最多产生一次该事件；理解器不能看到可执行 Tool Schema。

#### `RequestUnderstandingSkipped`

表示复杂度门控要求理解，但当前配置没有启用理解器。Runtime 必须明确记录原因，不能静默跳过。

#### `RequestUnderstandingCompleted`

表示可选的结构化请求理解已完成。Payload 包含版本化的 `IntentSet`、实体、歧义和缺失信息。Reducer 将它应用到 `RunState.intent_set`，而不是另建一份理解状态。

#### `RequestUnderstandingFailed`

表示理解器调用失败、返回了工具调用，或返回内容无法通过 `IntentSet` Schema 校验。默认结果是 `RunFailed`；不能把非法 JSON 当作理解成功。

#### `PlanCreated`

表示 Runtime 接受了 Plan Compiler 的计划结果。Payload 必须包含步骤、依赖、输入、输出和完成条件。

#### `PlanUpdated`

表示 Runtime 根据新的工具结果或用户输入接受了计划修改。必须包含修改原因和新版本号。

阶段 0 不记录 urgency 事件；没有具体 Policy 行为就不创建 urgency 字段。

阶段 7 的计划进度更新同样使用 `PlanUpdated`：payload 包含完整的新计划、递增版本号、当前步骤和更新原因。Runtime 不把计划更新当作 Tool 调用，也不允许 Compiler 直接写入事件。

### 3.5 Agentic Task 事件

#### `AgenticTaskStarted`

表示 Runtime 为当前 Run 创建了一个长期任务。Payload 包含 `task_id`、`task_type`、目标和任务版本。

#### `AgenticTaskAttached`

表示一个新的 Run 继续已有 Task。它只建立 `RunState.task_id` 引用，不创建重复任务。

#### `TaskObservationRecorded`

表示 Workflow 对一次能力结果完成了结构化观察。Payload 只保存受限摘要、当前合法调整选项和完成判断，不保存任意完整 Tool 输出。

#### `TaskAdaptationApplied`

表示 Runtime 接受并持久化了一个通过 Workflow 校验的 `ConstraintPatch`。非法字段、硬约束变化、超预算或不在当前选项中的 Patch 必须被拒绝。

#### `TaskFeedbackRecorded`

表示用户反馈被加入已有 Task 的反馈历史。

#### `AgenticTaskWaitingUser` / `AgenticTaskCompleted` / `AgenticTaskFailed`

分别表示任务等待用户、完成或失败。Task 状态保存在 TaskStore，Run Event Log 仍记录 Runtime 接受的事实；Tool 和 Workflow 不直接写入任何一种日志。

### 3.4 模型事件

#### `ModelTurnStarted`

表示 Runtime 开始一次模型调用。

```text
payload:
  iteration
  message_count
  available_tool_names[]
```

#### `ModelCallCompleted`

表示模型 Provider 返回原始响应已被 Adapter 接收。敏感的原始内容是否留存由后续隐私策略决定；canonical assistant message 必须通过 `AssistantResponseRecorded` 记录。

阶段 3 的 Runtime 只记录非敏感摘要：

```text
payload:
  iteration
  finish_reason?
  usage?:
    input_tokens?
    output_tokens?
  provider_metadata?:
    id?
    model?
    role?
```

API Key 和完整 Provider 原始响应不能进入 Event Log。

#### `ModelProtocolError`

表示模型响应无法转换为合法 canonical response。该事件通常导致 `RunFailed` 或 `RunTerminated`。

#### `RuntimeDecisionRecorded`

表示 Runtime 接受或拒绝了一个结构化 `AgentAction`。该事件用于审计自主决策边界，不代表动作已经执行。

```text
payload:
  action_type: final_answer | call_capability | ask_user |
               update_plan | update_task | retry | stop
  accepted: bool
  target_capability?
  tool_call_id?
  reason?
```

只有 `accepted=true` 的 `call_capability` 才能继续进入 `ToolCallRequested`；被拒绝的动作必须包含稳定原因。

### 3.5 工具事件

#### `ToolCallRequested`

表示 Runtime 接受了模型生成的工具调用并开始进入 Registry 管线。

如果调用来自 Workflow 的 decision point，也必须先记录 `RuntimeDecisionRecorded`，不能直接记录工具开始事件。

```text
payload:
  tool_call_id
  tool_name
  arguments
  iteration
```

#### `ToolCallStarted`

表示参数和权限检查通过，工具开始实际执行。

#### `ToolCallCompleted`

表示工具成功返回结果。Payload 包含规范化结果摘要和耗时。

#### `ToolCallFailed`

表示工具执行失败或超时。Payload 必须包含稳定错误类别、是否可重试和耗时。

#### `ToolCallRejected`

表示调用未执行，原因可能是非法参数、权限、Policy 或预算。

```text
payload:
  tool_call_id
  tool_name
  reason_code
  arguments_valid: bool
  executed: false
```

### 3.6 预算和恢复事件

#### `BudgetExceeded`

表示某一预算已达到上限。它必须包含预算名称、当前值和上限值。

#### `RetryScheduled`

表示 Runtime 根据 Tool 错误和 Policy 安排重试。重试必须消耗明确的预算。

#### `SnapshotCreated`

表示从事件序列归约并持久化了一个快照。

```text
payload:
  snapshot_id
  last_event_seq
  state_hash
```

#### `ContextSnapshotCreated`

表示本轮模型调用所使用的 ContextSnapshot 已经由 Context Assembler 生成。该事件只记录 Provider 名称、被省略的 Provider 和预算摘要，不要求持久化原始敏感内容。

```text
payload:
  iteration
  providers[]
  omitted_providers[]
  token_budget
  estimated_tokens
```

#### `CapabilityCandidatesResolved`

表示本轮 Context Snapshot 中实际暴露给模型的可调用能力候选已经确定。该事件不表示模型已经选择或执行能力。

```text
payload:
  iteration
  candidate_names[]
```

如果 Context Provider 因预算被省略，候选列表只包含最终 Snapshot 中仍然可见的能力。

#### `ContextCompactionStarted`

表示 Runtime 在模型调用前发现上下文接近预算，开始生成 run-local 上下文投影。
Payload 只记录迭代号、消息数量和压缩前的 token 估算，不记录完整敏感文本。

#### `ContextCompactionCompleted`

表示压缩后的 Summary + 最近消息投影已经生成。Payload 至少包含：

```text
iteration
before_estimated_tokens?
after_estimated_tokens
dropped_message_count
summary_version
covered_event_seq
compaction_state
```

Reducer 可以把 `compaction_state` 保存为可重建的 Run-local 投影；它不是四层
Memory，也不改变 canonical transcript。

#### `ContextCompactionFailed`

表示摘要调用超时、输出非法或其他压缩失败。Runtime 可以使用确定性最近消息
裁剪作为 fallback，但必须记录 `fallback_used=true`；如果仍超限，随后追加
`ContextBudgetExceeded`。

#### `ContextBudgetExceeded`

表示生成最终 ContextSnapshot 后仍然超过可用模型预算。它不允许静默删除当前
用户消息或未完成 Tool Call，Runtime 必须终止 Run 或进入明确的等待/缩小范围流程。

#### `CapabilitySelectionRecorded`

表示 Runtime 已经尝试解析模型选择的能力。它发生在 `ToolCallRequested` 之前，用于区分“模型提出了一个名字”和“Registry 确认了一个版本”。

```text
payload:
  name
  version?
  resolved: bool
```

`resolved=false` 时仍然会回到统一拒绝/工具结果管线，绝不会直接执行未注册能力。

## 4. Reducer 规则

Reducer 是纯归约组件：输入 `(RunState, Event)`，输出新的 `RunState`，不调用模型、工具、网络或时钟。

Reducer 必须验证：

- event 的 `run_id` 与状态一致；
- `seq` 正好是上一个序号加一；
- 当前状态允许该事件；
- tool result 能匹配已知的 tool call ID；
- 完成/失败/终止事件不会把已结束 Run 重新变成运行中；
- message 顺序和 tool call/result 关系完整。

非法事件必须拒绝应用并暴露恢复错误。

## 5. Session Snapshot 规则

Snapshot 是以下信息的序列化投影：

- 可恢复的 RunState；
- `last_event_seq`；
- Snapshot schema version；
- 状态哈希或完整性校验值。

Snapshot 不能替代 Event Log。恢复过程为：

```text
加载 Snapshot
  -> 校验 schema 和 state hash
  -> 从 last_event_seq + 1 读取事件
  -> 按 seq 顺序交给 Reducer
  -> 得到当前 RunState
```

没有 Snapshot 时，从 seq=1 开始重放。Snapshot 与 Event Log 不一致时，以 Event Log 为事实来源，并报告 Snapshot 无效。

### 5.1 当前实现边界

当前实现提供进程内和 Redis 两种实现。HTTP 默认使用 Redis Event Store 与 Snapshot Store；离线测试仍可使用进程内实现。

- Redis Event Store 按 `run_id` 存放事件，并用 `expected_seq` 做追加校验；
- Runtime 每次成功归约事件后写入 Snapshot，Snapshot 丢失或哈希不一致时从 Event Log 重建；
- `session_id` 只用于查找活动 Run 和隔离 Memory，恢复具体 Run 必须使用 `run_id`；
- `WAITING_USER` Run 可以跨进程恢复；处于 `RUNNING` 且可能有未确认工具副作用的 Run 默认标记为不可自动重放；
- HTTP Runtime 启动时会把上次进程遗留的 `RUNNING` Run 追加 `RunTerminated(process_restart_recovery)`；
- Redis/Chroma 的四层 Memory 持久化不替代 Event Log，也不包含完整的 RunState、事件顺序和工具消息链。

因此必须始终保持 `last_event_seq` 校验、顺序重放和 Event Log 优先原则。

## 6. 事件与消息的关系

模型协议所需的 transcript 不是独立的日志。所有 canonical messages 必须由事件应用产生或在创建 Run 时通过事件进入状态。

特别是工具调用必须满足：

```text
AssistantResponseRecorded(tool_calls=[id...])
  -> ToolCallRequested(id)
  -> ToolCallStarted(id) / ToolCallRejected(id)
  -> ToolCallCompleted(id) 或 ToolCallFailed(id)
  -> ToolResultRecorded(id)
  -> 下一次 ModelTurnStarted
```

没有对应 Tool Result message 的 Tool Call 不得发送给下一轮模型。

自主动作的最小事件关系为：

```text
ModelCallCompleted
  -> RuntimeDecisionRecorded(accepted=true, call_capability)
  -> ToolCallRequested
  -> ToolResultRecorded
```

如果动作是 `ask_user`、`update_plan` 或 `stop`，则不能产生 ToolCallStarted；应分别产生等待、计划更新或终止相关事件。

## 7. 阶段 0/1/2/3/4 事件验收

阶段 0 的后续 MVP 测试至少需要验证：

1. 正常工具调用产生完整事件链和合法消息链。
2. 非法参数产生 `ToolCallRejected` 和结构化 error tool result。
3. 工具失败产生 `ToolCallFailed`，并按预算决定重试或继续。
4. 达到预算产生 `BudgetExceeded` 和 `RunTerminated`。
5. 达到最大循环次数产生 `RunTerminated`。
6. Reducer 可以从 Event Log 重建与运行中一致的 RunState。
7. 简单请求只产生复杂度分类，不产生理解开始/完成事件。
8. 复杂请求的理解结果通过 `RequestUnderstandingCompleted` 进入 RunState，并在下一轮 ContextSnapshot 中可见。

## 8. Memory 生命周期事件（阶段 5B/5C）

阶段 5A 冻结了事件名称和 Payload 边界。阶段 5B 接入读取事件；阶段 5C 接入写入结果和成功层级审计事件。

### `MemoryReadCompleted`

表示 Runtime 已收到一次记忆读取结果。事件只记录摘要元数据：

```text
payload:
  overall_status: ok | partial | unavailable | skipped
  plan: {user_id, session_id, episodic_scope, reason, ...}
  working_count
  summary_available
  profile_available
  episodic_count
  layer_status
  errors
```

不记录完整 Summary、Profile 或 Episodic 文本。

### `MemoryReadFailed`

表示 MemoryReader 无法完成读取。它是可降级事件，不自动把 Run 标记为失败。

```text
payload:
  layer?
  error_type
  retryable
```

### `MemoryWriteCompleted`

表示 Run 结束阶段的记忆写入已返回结构化结果。

```text
payload:
  overall_status
  layer_status
  written_counts
  details
```

### `MemoryWriteFailed`

表示记忆写入失败或部分失败。它不能覆盖已经生成的最终回答。

```text
payload:
  layer?
  error_type
  retryable
```

对于结构化的部分失败，payload 还包含 `layer_status`、`written_counts` 和 `errors`。该事件不改变 Run 的完成/失败状态。
```

### `MemorySummaryUpdated`

表示 Summary Store 接受了一个更高版本摘要。只记录 `session_id`、版本、覆盖到的事件序号和摘要长度，不记录摘要全文。由 Runtime 根据 `MemoryWriteResult.details` 追加。

### `MemoryProfileUpdated`

表示经过 Policy 和 Consolidator 后，Profile Store 接受了更新。记录用户范围、版本和更新数量。

### `MemoryEpisodicRecorded`

表示一个或多个结构化历史事件已被接受。只记录事件 ID、用户/会话范围和实体引用，不记录原始聊天全文。

所有 Memory 事件仍由 Runtime 统一追加。Store、Extractor、Compactor 和 Context Provider 不得直接写 Event Log。

