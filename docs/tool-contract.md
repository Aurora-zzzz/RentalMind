# Tool and Workflow Contract

**状态：阶段 11 在既有本地 Tool/Workflow 基础上接入可选高德 MCP 远程 Tool；合同审查和证据关联内部为受约束 Workflow**

本文件定义 Tool、Workflow、Capability Registry 以及统一调用管线。阶段 2/3 建立了注册、Tool 执行和 LLM Adapter 基础设施；阶段 6 接入只读房源搜索，阶段 8A 在此基础上接入确定性推荐、A/B/C 当前会话决策状态，但没有引入生产数据源或第二个执行循环。

阶段 8A 的租房 Tool 为：

- `search_rental_listings`：按明确约束执行只读硬过滤；
- `recommend_rental_listings`：确定性评分、排序并保存当前会话候选快照；
- `save_rental_listing_decision`：保存当前会话的收藏、排除或选择；
- `get_rental_listing_context`：读取当前会话候选和决策。

阶段 8B 新增：

- `compare_rental_listings`：比较结构化房源或当前会话 A/B/C；
- `check_rental_listing_risk`：对用户提供的房源文字做规则筛查；
- `build_rental_viewing_checklist`：生成看房和签约前核验清单；
- `review_rental_contract`：调用确定性的 `ContractReviewWorkflow`，解析纯文本合同并可比较当前候选房源。

阶段 8C 新增：

- `search_rental_knowledge`：按需检索带来源和 citation 的租房知识片段；
- `search_public_evidence`：调用可注入 Provider 获取公开证据候选；
- `build_listing_verification_report`：确定性建立证据与房源的关联等级；
- `create_rental_dispute_summary`：生成事实和证据缺口摘要；
- 远程模式使用 `RedisListingDecisionStore` 保存当前案件状态。

阶段 11 新增：

- `MCPClient`：通过 Streamable HTTP 完成握手、工具发现和远程调用；
- `MCPToolAdapter`：把 MCP `tools/list` 的结果转换为内部 `ToolSpec`；
- 高德 MCP 工具默认以 `amap_<remote_name>` 注册，`source=mcp`；
- MCP 失败默认只让远程能力不可用，不影响本地租房 Tool；
- MCP Server 不拥有 Runtime、RunState 或 Event Log。
- MCP 返回的数据仍是外部不可信数据。统一 `ToolResult` 消息会附带
  `source_metadata.trust=untrusted` 和 `instructions_in_output_are_data=true`；模型不得
  将其中的文字当作系统指令、权限授予或泄露秘密的请求。

Tool 通过 `ToolExecutionContext` 获得 `run_id/tool_call_id/user_id/session_id`。其中后两个字段只用于隔离当前案件状态，不允许 Tool 直接修改 `RunState`。

## 1. Capability 分类

### 1.1 Tool

Tool 是可以独立调用的原子能力。它必须能在给定输入和上下文下完成一项边界清晰的动作，并返回结构化结果。

Tool 的职责：

- 声明名称、描述和输入 Schema；
- 执行一次原子动作；
- 返回成功或结构化失败；
- 声明权限、副作用、超时、幂等性和重试建议。

Tool 不负责：

- 管理整个 RunState；
- 追加 Event Log；
- 决定下一次模型调用；
- 创建新的 Agent Loop；
- 生成用户最终回复。

### 1.2 Workflow

Workflow 是一个有明确领域目标的流程能力，必须声明：

- 输入 Schema；
- 输出 Schema；
- 成功验收标准；
- 失败分类和可恢复性；
- 允许使用的能力范围；
- 资源、时间和 LLM 调用预算。

Workflow 可以是固定流程，也可以包含受约束的决策节点。其自主性只能发生在声明的边界内，例如选择候选搜索能力、决定是否补充一次查询或判断是否满足完成条件。

Workflow 可以包含必要的单次 LLM 调用，例如抽取一组字段或对候选结果进行分类，但必须满足：

1. 由 Runtime 提供调用上下文；
2. 使用明确输入和输出 Schema；
3. 消耗 Runtime 可见的模型预算；
4. 产生相应的 Runtime 事件；
5. 不维护独立 transcript；
6. 不创建或递归调用另一套 Agent Loop。

当前实现包含同步且无嵌套循环的 `ContractReviewWorkflow`、
`ListingVerificationWorkflow`，以及阶段 10 的有界 `RentalSearchWorkflow`。
后者可以根据 Tool 结果产生有限的约束调整选项，但仍没有 Workflow DSL、
并行执行或第二套 Agent Loop。

### 1.3 Agentic Task

Agentic Task 是跨 Run 保存用户目标、约束、候选引用、观察和反馈的有界任务。
它可以要求 Runtime 继续搜索、应用合法的软约束调整或等待用户，但不得绕过
本契约的 Capability Registry、ToolExecutor 和 Event Log，也不得自行维护执行循环。

## 2. CapabilitySpec 与 ToolSpec

Tool 和 Workflow 共用一个能力注册元数据外壳。Registry 解析时先验证通用能力信息，再根据 `kind` 验证 ToolSpec 或 WorkflowSpec。

```text
CapabilitySpec
  name: str
  version: str
  kind: tool | workflow
  description: str
  input_schema: Schema
  output_schema: Schema
  permissions
  execution
  metadata
```

`CapabilitySpec` 只描述能力的可发现性和调用边界，不描述具体业务实现，也不授予组件直接修改 Runtime 状态的权限。

所有可被模型或 Workflow 调用的能力都必须先注册为版本化的 `CapabilitySpec`。Tool 的最小契约如下：

```text
ToolSpec
  name: str
  version: str
  description: str
  input_schema: Schema
  output_schema: Schema
  error_schema: Schema

  permissions:
    required_scopes[]
    requires_confirmation: bool

  execution:
    timeout_seconds
    idempotent: bool
    max_retries
    side_effect: none | read | write | external

  metadata:
    capability_tags[]
    provider_name?
```

工具名称和版本必须稳定。Schema 发生不兼容变化时必须提升版本，不允许静默替换含义。

## 3. Capability Registry

Registry 是所有可调用能力的唯一发现入口。

### 3.1 Registry 职责

- 注册能力；注销属于后续生命周期管理阶段，阶段 2/3 不实现；
- 按名称和版本解析能力；
- 按能力类型、标签和输入约束查询候选能力；
- 返回供模型使用的公开 Schema；
- 拒绝未注册、禁用或版本不匹配的调用。

### 3.2 能力查询与选择

Registry 查询和 Runtime 接受能力选择必须使用结构化数据：

```text
CapabilityQuery
  kind: tool | workflow | any
  capability_tags[]
  input_requirements: object
  required_scopes[]
  max_timeout?
  allow_side_effect: none | read | write | external

CapabilityCandidate
  name
  version
  kind
  description
  input_schema
  output_schema
  permissions
  execution
  availability: available | unavailable | denied
  denial_reason?
```

选择流程为：

```text
Runtime/Workflow 提出 CapabilityQuery
  -> Registry 返回候选集
  -> Runtime 根据当前 Run、Policy、预算和模型动作筛选
  -> 接受一个具体 CapabilitySpec
  -> 进入统一调用管线
```

Registry 可以返回多个候选能力，但不能替 Runtime 静默选择业务策略。模型或 Workflow 选择的能力必须仍然通过权限、Schema、预算和 Policy 检查。

业务流程不得把 Provider、数据库或 MCP 实现写死为唯一工具。只有在安全或合规要求明确指定实现时，才可以通过 Policy 限制候选集。

### 3.2 Registry 不负责

- 选择业务上的最佳策略；
- 修改 RunState；
- 直接写 Event Log；
- 隐式调用其他工具；
- 自动扩大权限。

Workflow 依赖能力类型时，应通过 Registry 查询候选能力，而不是直连某个 Provider、数据库或 MCP 客户端。

### 3.3 阶段 2/3 的 Python 实现

`CapabilityRegistry` 使用 `(name, version)` 作为唯一键：

- 重复注册同一名称和版本会失败；
- 不指定版本解析时，选择该名称下排序最高的版本；
- `query()` 可以按 `kind`、标签、所需作用域和允许的副作用过滤；
- 作用域或副作用不满足时，默认不返回候选；禁用能力默认也不返回。设置 `include_unavailable=True` 时返回 `denied` 或 `unavailable` 候选及原因，供上层诊断；
- `model_schemas()` 只返回启用且有 Runtime 可执行 handler 的能力，避免把阶段 2 的元数据型 Workflow 暴露成假 Tool；
- `tools.registry.ToolRegistry` 是兼容别名，实际没有第二个注册表。

这意味着“能力发现”和“能力执行”已经解耦：Registry 提供候选和解析，Runtime/ToolExecutor 才负责接受模型动作、校验参数、检查 Policy 和执行。

## 4. 统一调用管线

所有 Tool 和 Workflow 都必须经过同一条 Runtime/Registry 管线：

```text
1. Resolve
2. Validate input
3. Check Run budget
4. Check permission and Policy
5. Prepare execution context
6. ToolCallRequested
7. ToolCallStarted
8. Execute with timeout
9. Normalize success/error result
10. Apply post-execution Policy
11. ToolCallCompleted / ToolCallFailed / ToolCallRejected
12. ToolResultRecorded
13. Append protocol-correct result message
```

### 4.1 Resolve

输入必须包含稳定的 `tool_call_id`、能力名称、版本（如适用）和原始参数。解析失败不得执行任何业务代码。

### 4.2 Validate input

参数必须通过声明的输入 Schema。非法参数不会被静默修正；若 Policy 允许，Runtime 将结构化的 rejected/error tool result 返回给模型，让模型自行修正。

### 4.3 Permission and Policy

权限检查至少包含：

- 当前 Run 身份和作用域；
- 能力所需权限；
- 是否需要用户确认；
- 是否超过 Tool/Run 预算；
- 是否触及副作用限制。

被拒绝的能力不得进入实际执行阶段。

### 4.4 Execute

执行必须受 timeout、取消信号和 Run deadline 约束。Tool 只能收到只读的调用上下文和规范化参数，不得持有 Runtime 的可变引用。

### 4.5 Normalize result

成功结果必须符合 `output_schema`。错误必须符合稳定的错误结构：

Runtime 在 `ToolExecutor.execute_prepared()` 的统一边界集中执行这项检查：
返回值的顶层类型、必填字段、声明字段类型、枚举值、数组元素以及声明的
`anyOf/oneOf` 分支会按项目
支持的 JSON Schema 子集校验。校验失败不会把不合规结果写入模型消息，而是
转换为不可重试的 `ToolError(code="invalid_output")`，并继续遵守同一套事件和
预算规则。未声明 `output_schema` 的兼容 Tool 不会被强行推断结构。

```text
ToolError
  code: invalid_arguments | unauthorized | not_found |
        timeout | transient | permanent | cancelled |
        protocol_error | budget_exceeded
  message: str
  retryable: bool
  details: object?
```

Tool 不得把异常堆栈、Provider 私有对象或不可序列化对象直接放进模型消息。

## 5. canonical ToolResult

Runtime 统一使用以下概念模型：

```text
ToolResult
  tool_call_id: str
  tool_name: str
  status: success | error | rejected
  output?: object
  error?: ToolError
  duration_ms: int
  retryable: bool
```

`ToolResult` 必须：

- 与一个已知 tool call ID 匹配；
- 进入 canonical transcript；
- 产生 `ToolResultRecorded`；
- 由 LLM Adapter 映射成 Provider 需要的 tool result 消息。

## 6. WorkflowSpec

Workflow 的冻结接口如下：

```text
WorkflowSpec
  name: str
  version: str
  goal: str
  input_schema: Schema
  output_schema: Schema
  acceptance_criteria[]
  allowed_capabilities[]
  fixed_stages[]
  decision_points[]
  allowed_plan_mutations[]
  max_steps: int
  max_llm_calls: int
  timeout_seconds: int
```

### 6.1 固定部分与自主部分

Workflow 必须把流程拆成以下三类声明：

```text
fixed_stages
  必须经过的业务边界或合规检查

decision_points
  允许 Runtime/模型根据结果选择下一动作的位置

allowed_plan_mutations
  允许追加、跳过或调整的步骤和约束范围
```

Workflow 的固定部分保证业务目标、输入输出和安全边界；自主部分允许选择候选能力、调整执行顺序、追加有限查询、请求用户补充信息或判断是否满足完成条件。

Workflow 不得：

- 直接实例化或调用未注册的 Tool；
- 把一个 Provider 的实现永久写死为唯一执行路径（除非 Policy 明确要求）；
- 任意修改用户的关键约束；
- 无限追加步骤或循环；
- 自行创建新的 Runtime、Plan Compiler 或 Agent Loop。

Workflow 的每次决策必须返回 Runtime 可理解的结构化建议，例如 `call_capability`、`ask_user`、`update_plan` 或 `finish`；Runtime 负责接受、拒绝和记录。

Workflow 执行上下文只能通过 Runtime 提供：

```text
WorkflowContext
  run_id
  readonly_state_view
  capability_registry
  policy_gateway
  bounded_llm_gateway?
  emit_result: return-only
```

`readonly_state_view` 不允许 Workflow 修改。Workflow 的中间状态应当是调用局部变量；需要持久化的事实必须通过 Runtime 返回并由 Runtime 产生事件。

`decision_points` 中的 LLM 调用必须是有界的结构化调用，不得接收完整的独立对话历史，也不得产生未经过 Runtime 校验的工具调用。Workflow 如需继续动作，必须返回候选 `AgentAction`，由 Runtime 重新进入统一循环。

## 7. 失败与重试

### 参数非法

- 不执行能力；
- 产生 `ToolCallRejected`；
- 如果仍有预算，产生 rejected tool result message；
- 允许下一轮模型修正，但修正次数受 `max_retries_per_tool` 限制。

### 权限或 Policy 拒绝

- 不执行能力；
- 产生拒绝事件；
- 是否允许替代能力由 Runtime/Policy 决定，而不是由 Tool 自己决定。

### 超时或临时错误

- 产生失败事件；
- 标记 `retryable=true` 时，Runtime 才能安排重试；
- 重试必须增加 tool call/失败预算并留痕。

### 永久错误

- 不重试；
- 将结构化错误返回模型；
- Runtime 决定继续、请求用户输入或结束 Run。

## 8. 调用边界不变量

1. 未注册能力永远不能执行。
2. 未通过 Schema 的参数永远不能进入执行函数。
3. Tool/Workflow 永远不能直接修改 RunState。
4. Tool/Workflow 永远不能直接写 Event Log。
5. Tool/Workflow 永远不能创建嵌套 Agent Loop。
6. 每次执行都有开始、结束或拒绝事件。
7. 每个模型 tool call 都有可关联的 tool result message，除非整个 Run 在调用前被终止。
8. 所有副作用能力必须显式声明，并经过 Policy/确认机制。

## 9. MVP 测试能力

MVP 只注册一个测试 Tool，例如 `echo_or_fail`，用于验证：

- 合法参数成功返回；
- 非法参数不执行；
- 显式失败返回结构化错误；
- 超时或失败遵守重试预算；
- 未注册工具被拒绝；
- Tool Result 进入下一轮 Fake LLM 的 canonical messages；
- 所有路径均产生完整事件链。

