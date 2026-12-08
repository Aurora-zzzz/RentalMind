# 阶段 2 开发说明：统一能力注册与 Context Provider

本文面向第一次接触 Agent Runtime 的开发者。它不仅列出“改了哪些文件”，还解释每个文件在请求链条中什么时候被调用、它能做什么、不能做什么，以及如何判断阶段 2 是否真的完成。

阶段 2 的核心原则是：**让能力发现和上下文组装变得可扩展，但不增加第二个 Agent 控制中心。**

## 1. 这一阶段要解决什么问题

阶段 1 已经有一个能运行的 Runtime，但它仍然把“可调用能力”和“发给模型的上下文”看成比较简单的固定对象。阶段 2 只解决两个基础问题：

1. 能力怎样被统一登记、查询和解析；
2. 每一轮模型调用需要哪些上下文，怎样按规则组装。

这一阶段不是在实现租房业务，也不是在实现意图识别或规划器。它是在给后续业务组件准备清晰的插槽。这样以后增加真实 Tool、Workflow 或记忆 Provider 时，新增的是能力或 Provider，而不是再复制一套执行循环。

## 2. 先记住一条主线

一次运行的主线现在是：

```text
用户输入
  -> Runtime 创建并推进 RunState
  -> ContextAssembler 收集本轮上下文
  -> ContextSnapshot 提供 messages 和能力 Schema
  -> LLM/Fake LLM 选择回答或能力
  -> Runtime 记录模型决定
  -> Registry 解析能力
  -> ToolExecutor 校验、授权、执行
  -> 结果写回 canonical messages 和 Event Log
  -> 下一轮 Runtime
```

注意：Context Provider 不执行工具，Registry 不决定业务策略，Tool 不推进 RunState。Runtime 仍是唯一的控制中心。

可以把它理解为两个基础设施问题：

```text
Capability Registry = “现在有哪些能力可以被发现和解析？”
Context Provider    = “这一轮模型应该看到哪些信息？”
Runtime             = “模型提出动作后，是否接受、怎样执行、何时结束？”
```

三者不能互相越权。Registry 不能替 Runtime 选择业务策略，Provider 不能替 Runtime 执行 Tool，模型也不能绕过 Registry 直接调用 Python 函数。

## 3. 新增文件和作用

### 3.1 `src/rentalmind/capabilities/models.py`

这里放“能力的共同描述”，不是放具体业务实现。

- `CapabilityKind`：区分 `tool`、未来的 `workflow` 和 `agentic_task`；
- `CapabilitySpec`：描述名称、版本、输入输出 Schema、标签、作用域、副作用、超时和启用状态；
- `CapabilityQuery`：描述想查什么能力，例如只查带某个标签、满足某些作用域的 Tool；
- `CapabilityCandidate`：查询结果，除了能力信息外，还带 `available/denied` 和拒绝原因。

如果你要新增一种能力，先思考它的元数据是否能用 `CapabilitySpec` 表达，而不是先写一个新的 Registry。

### 3.2 `src/rentalmind/capabilities/registry.py`

`CapabilityRegistry` 是所有能力的唯一登记处。

- `register()`：注册 `(name, version)`，重复版本直接报错；
- `resolve()`：Runtime 根据模型给出的名称解析具体版本；不指定版本时选择该名称下排序最高的版本；
- `query()`：返回结构化候选，可按类型、标签、作用域和副作用过滤；
- `model_schemas()`：只把当前真正有执行 handler 的能力暴露给模型。

最后一条很重要：阶段 2 可以登记未来 Workflow 的元数据用于发现，但当前 ToolExecutor 只能执行真正的 Tool。因此不能把“登记过”误认为“已经可以执行”。

如果有人手工让模型调用一个元数据型 Workflow，ToolExecutor 会在执行前返回结构化的 `not_executable` 拒绝，不会因为 Registry 能解析名称就把它当作普通函数调用。

### 3.3 `src/rentalmind/tools/spec.py` 和 `tools/registry.py`

`ToolSpec` 现在继承 `CapabilitySpec`，只额外增加 Tool 的本地 `handler` 和幂等性信息。这样 Tool 没有另一套元数据格式。

`tools/registry.py` 不再实现一个新类，而是把旧名字 `ToolRegistry` 指向 `CapabilityRegistry`。旧代码可以继续导入，但实际只有一份 `_capabilities`，避免两个注册表逐渐不一致。

### 3.4 `src/rentalmind/context/models.py`

这里定义上下文的中间结果：

- `ContextBlock`：一个 Provider 贡献的一块上下文，包含来源、内容、优先级、估算 token 数和敏感级别；
- `ContextSnapshot`：Assembler 选完后的本轮只读快照，包含 messages、tool schemas、使用了哪些 Provider、哪些 Provider 因预算被省略。

Snapshot 不是 RunState，也不会被后续组件修改。它只代表“这一次模型调用看到的输入”。如果 transcript Provider 因预算或策略被省略，Assembler 不会偷偷从 RunState 再复制一份消息；Snapshot 会如实留下空的 messages 和被省略 Provider，避免预算看起来生效、实际上又被绕过。

### 3.5 `src/rentalmind/context/provider.py`

这里定义 Provider 的最小接口：

- `name`：日志中可识别的来源名；
- `priority`：预算不足时先保留谁；
- `token_budget`：单个 Provider 的预算；
- `supports()`：当前 Run 是否适用；
- `collect()`：只读收集一个 `ContextBlock`。

Provider 收到的是 `ProviderContext`，其中只有只读的 RunState 和 Registry 入口。它不能追加事件、执行工具或启动另一套 Agent。

### 3.6 `src/rentalmind/context/providers/transcript.py`

`TranscriptProvider` 把 RunState 中的 canonical messages 放入 ContextSnapshot。它优先级最高，因为模型首先需要知道对话和工具结果。

### 3.7 `src/rentalmind/context/providers/capabilities.py`

`CapabilityCatalogProvider` 从 Registry 获取当前可执行能力的 Schema。它不写死某个菜单，也不直接选择某个工具；模型看到的是当下注册结果。

### 3.8 `src/rentalmind/context/assembler.py`

Assembler 是 Provider 的唯一编排者：

1. 按 `priority` 排序 Provider；
2. 询问 `supports()`；
3. 调用 `collect()`；
4. 应用 Provider 自己的预算和全局预算；
5. 把被省略的来源记录下来；
6. 生成不可变 ContextSnapshot。

因此，Provider 之间不互相调用，预算也不由某个 Provider 偷偷决定。

### 3.9 `src/rentalmind/runtime/context.py`

这是兼容层。阶段 1 代码可能从这里导入 `MinimalContextAssembler`，所以保留这个名字，但它实际继承统一的 `ContextAssembler`。以后新代码应直接从 `rentalmind.context` 导入。

## 4. Runtime 发生了什么变化

`runtime/loop.py` 每轮模型调用前现在执行：

1. 用当前 RunState 调用 ContextAssembler；
2. 追加 `ContextSnapshotCreated`，记录 Provider 和预算摘要；
3. 追加 `CapabilityCandidatesResolved`，记录模型真正能看到的候选名称；
4. 把 Snapshot 交给 Fake LLM；
5. 模型提出 Tool Call 后，先追加 `CapabilitySelectionRecorded`；
6. 再进入原有 `ToolCallRequested -> 校验 -> Policy -> 执行 -> ToolResultRecorded` 链条。

这两个新增事件分别回答两个不同问题：

- `CapabilityCandidatesResolved`：这一轮模型有哪些能力可选？
- `CapabilitySelectionRecorded`：模型选了哪个名字，Registry 是否解析成功？

它们不会修改 RunState 中的业务事实，因此 Reducer 只验证运行状态并保持状态不变。

## 5. 测试文件在验证什么

### `tests/capabilities/test_registry_query.py`

验证版本解析、类型和标签过滤，以及作用域/副作用不满足时的 `denied` 候选和原因。

### `tests/context/test_provider_assembly.py`

验证内置 Provider 的固定排序、messages 和能力 Schema 能进入 Snapshot，也验证开发者可以添加一个自定义 Provider 而不改 Runtime。

### `tests/context/test_context_budget.py`

验证全局预算不足时，低优先级能力目录被确定性地省略，而不是悄悄超预算。

### `tests/runtime/test_capability_context_integration.py`

验证 Fake LLM 读取动态能力目录后选择正确 Tool，Tool 结果进入下一轮，并且 Runtime 记录了能力解析事件。

### 原有 `tests/runtime/`

这些测试继续验证工具失败、非法参数、重试预算、最大循环次数和 Reducer 回放，确保新增基础设施没有破坏阶段 1 的主循环。

## 6. 这一步没有做什么

阶段 2 明确没有：

- 真实 LLM Provider；
- 意图识别或多意图识别；
- Plan Compiler；
- urgency；
- 租赁领域 Tool 或 Workflow；
- 数据库、Redis、RAG、MCP、长期记忆；
- 流式响应和多 Agent。

后续如果加入 Workflow，它必须先作为一种明确的 `CapabilityKind` 注册，再由 Runtime 统一调用；不能在 Workflow 内部复制一套 Agent Loop。

## 7. 为什么参考 pi-main，但没有把 pi-main 搬进来

本项目仍然是 Python 项目，`D:\LLM\pi-main` 是 TypeScript Agent 基座。阶段 2 参考的是它的分层思想，而不是把 TypeScript 文件逐个翻译：

- Runtime 负责唯一的模型—工具循环；
- 消息使用 Runtime 自己的 canonical 格式；
- Tool 在执行前统一准备、校验、授权和超时控制；
- 模型 Provider 的差异留在 LLM Adapter；
- 能力是可注册、可发现、可替换的，而不是把业务函数写死在主循环。

没有迁移 pi-main 中与本项目无关的内容：

- Shell、Git、Worktree 和编码文件工具；
- TUI、插件 UI 和编码专用会话；
- TypeScript 依赖和 Provider 实现；
- pi-main 自己的编码任务语义。

因此阶段 2 的结果是“Python Runtime 的能力和上下文基础设施”，不是 pi-main 的 Python 镜像。

## 8. 四个需要分清的概念

### 8.1 CapabilitySpec：能力的身份证

`CapabilitySpec` 只描述能力是什么以及调用边界是什么，例如：

```text
name              能力名称
version           能力版本
kind              tool / workflow / agentic_task
input_schema      输入参数格式
output_schema     输出结果格式
required_scopes   需要的权限
side_effect       none / read / write / external
enabled           是否允许被发现
```

它不包含 RunState，也不决定下一步做什么。它像一张能力目录卡片。

### 8.2 CapabilityRegistry：唯一能力目录

Registry 负责“登记、查询、解析”，不负责“执行和业务选择”。

例如模型提出 `upper`：

```text
Runtime
  -> Registry.resolve("upper")
  -> 得到具体版本的 ToolSpec
  -> ToolExecutor 校验和执行
```

如果名称不存在，或者解析到的是没有执行 handler 的 Workflow 元数据，Runtime 都不能直接执行。

### 8.3 Context Provider：一个只读信息来源

Provider 只回答一个问题：“我能为本轮模型提供哪一块上下文？”

当前有两个 Provider：

- `TranscriptProvider`：提供 canonical messages；
- `CapabilityCatalogProvider`：提供当前可执行 Tool 的 Schema。

以后增加记忆、用户偏好或检索结果时，应该新增 Provider，而不是在 Runtime 中追加一串写死的 `if/else`。

### 8.4 ContextSnapshot：本轮模型输入的快照

Snapshot 不是持久化状态，也不是第二个 RunState。它只是当前这一轮调用的只读输入：

```text
messages
tool_schemas
selected provider names
omitted provider names
estimated token usage
```

如果预算不够，Provider 被省略，Snapshot 必须如实体现省略结果。不能先标记“省略”，然后又从 RunState 偷偷补回同一内容。

## 9. 阶段 2 的完整文件地图

下面按照请求实际经过的顺序说明文件作用。

### 9.1 项目入口和兼容导出

#### `src/rentalmind/capabilities/__init__.py`

集中导出能力模型和 Registry，方便上层使用：

```python
from rentalmind.capabilities import CapabilityRegistry, CapabilitySpec
```

它不保存任何运行状态。

#### `src/rentalmind/context/__init__.py`

集中导出 ContextAssembler、Provider 接口和 Snapshot 类型。它只是包的公共入口，不参与执行循环。

#### `src/rentalmind/runtime/context.py`

阶段 1 的兼容入口。`MinimalContextAssembler` 继承统一的 `ContextAssembler`，避免旧导入立即失效。新代码应该直接从 `rentalmind.context` 导入。

#### `src/rentalmind/tools/registry.py`

阶段 1 兼容入口：

```text
ToolRegistry = CapabilityRegistry
```

这里没有第二份数据结构，目的是让旧测试和旧调用方平滑迁移。

### 9.2 能力层

#### `src/rentalmind/capabilities/models.py`

定义能力类型、可用性、能力描述、查询条件和候选结果。它只定义数据，不调用模型或 Tool。

#### `src/rentalmind/capabilities/registry.py`

保存唯一的 `_capabilities` 字典，键是 `(name, version)`。它提供：

```text
register  防止同名同版本重复注册
resolve   解析指定版本或自然排序最高版本
available 返回启用能力
query     按类型、标签、权限和副作用筛选候选
model_schemas 返回真正有 handler 的可执行能力
```

`model_schemas()` 特别重要：阶段 2 可以登记 Workflow 元数据，但它们没有被 ToolExecutor 执行。因此模型只会看到当前确实可执行的 Tool。

#### `src/rentalmind/tools/spec.py`

`ToolSpec` 继承 `CapabilitySpec`，在共同元数据上增加：

- `handler`：真正执行一次 Tool 的函数；
- `idempotent`：是否幂等。

它还定义 `ToolError`、`ToolResult` 和 `ToolExecutionContext`，负责把 Python 异常转换为 Runtime 可理解的结构化结果。

### 9.3 Context 层

#### `src/rentalmind/context/models.py`

定义 `ContextBlock` 和 `ContextSnapshot`。Provider 返回 Block，Assembler 将多个 Block 选择后组成 Snapshot。

#### `src/rentalmind/context/provider.py`

定义 Provider 接口和只读的 `ProviderContext`。它明确 Provider 只能读取 RunState 和 Registry。

#### `src/rentalmind/context/providers/transcript.py`

从 RunState 读取 canonical messages，并估算 token 使用量。它不改变 messages。

#### `src/rentalmind/context/providers/capabilities.py`

从 Registry 读取可执行能力 Schema，并把它们放入上下文。这里没有写死 `echo`、`search` 或任何租赁菜单。

#### `src/rentalmind/context/assembler.py`

统一编排 Provider：排序、询问是否适用、收集 Block、应用预算、记录省略来源、生成 Snapshot。Provider 之间不互相调用。

### 9.4 Runtime 和执行层的修改

#### `src/rentalmind/runtime/loop.py`

Runtime 每轮增加三件事：

1. 用 ContextAssembler 生成 Snapshot；
2. 记录候选能力事件；
3. 模型提出调用后记录能力解析结果，再进入原有 Tool 管线。

Runtime 构造器还可以接收 `context_providers` 和 `context_token_budget`。因此未来增加记忆或检索 Provider 时，调用方可以注入 Provider，不需要在 Runtime 内部写新的分支；如果不传，则继续使用阶段 2 的两个默认 Provider。

它仍然是唯一可以推进 RunState 和决定结束的组件。

#### `src/rentalmind/runtime/events.py`

增加两个阶段 2 事件：

```text
CapabilityCandidatesResolved
CapabilitySelectionRecorded
```

前者记录“本轮模型看到了什么”，后者记录“模型选了什么以及是否解析成功”。

#### `src/rentalmind/runtime/reducer.py`

对这两个事件进行状态合法性检查，但不把它们当成新的业务事实。它们不会创建第二份能力状态，也不会绕过 Runtime 修改 RunState。

#### `src/rentalmind/tools/executor.py`

增加执行边界检查：只有 `kind=tool` 且有 handler 的能力才能进入 Tool 执行；元数据型 Workflow 会收到 `not_executable` 的结构化拒绝。

### 9.5 测试层

#### `tests/capabilities/test_registry_query.py`

验证重复注册、版本解析、类型/标签过滤、权限和副作用拒绝、禁用能力的可见性，以及元数据型 Workflow 不可直接执行。

#### `tests/context/test_provider_assembly.py`

验证内置 Provider 顺序、自定义 Provider 注入，以及显式传入空 Provider 集合时不会偷偷恢复默认 Provider。

#### `tests/context/test_context_budget.py`

验证低优先级能力目录会被预算省略，且 transcript 被省略后不会被隐式回填。

#### `tests/runtime/test_capability_context_integration.py`

验证 Fake LLM 读取 Registry 动态生成的能力目录，选择 `upper`，执行后在下一轮读取 Tool Result。

#### `tests/runtime/test_happy_path.py`

在阶段 1 的闭环基础上，额外检查候选解析和能力选择事件顺序。

其余 Runtime 测试继续保证阶段 1 的失败、重试、超时、预算和 Event Replay 行为不被破坏。

## 10. 如何验收阶段 2

在 `D:\LLM\RentalMindAgentPy` 执行：

```powershell
python -m pytest -q -W error
python -m compileall -q src tests
```

阶段 2 完成的判据是：所有测试通过；模型看到的能力来自 Registry 而不是写死菜单；Context 来自可组合 Provider；预算省略可观察；工具结果仍然通过 canonical message 回到下一轮模型；没有新增第二个 Runtime 或第二份状态事实。

## 11. 一次正常请求的完整示例

假设已经注册两个测试 Tool：`upper` 和 `lower`，用户输入：

```text
把 Mixed 转成大写
```

### 第一步：Runtime 创建 Run

Runtime 创建唯一的 `RunState`，追加：

```text
RunCreated
RunStarted
UserMessageAppended
```

状态进入 `running`。此时还没有意图识别，也没有 Plan，因为这是一个简单单目标请求。

### 第二步：Assembler 组装上下文

Runtime 调用 `ContextAssembler`：

```text
TranscriptProvider
  -> 提供用户消息

CapabilityCatalogProvider
  -> 从 Registry 发现 upper 和 lower
```

Assembler 生成：

```text
ContextSnapshot(
  messages=[用户消息],
  tool_schemas=[upper, lower],
  provider_names=[transcript, capability_catalog],
)
```

Runtime 追加：

```text
ContextSnapshotCreated
CapabilityCandidatesResolved(candidate_names=["lower", "upper"])
ModelTurnStarted
```

### 第三步：模型选择能力

Fake LLM 读取 Snapshot，返回：

```text
call_capability
  tool_name: upper
  arguments: {"value": "Mixed"}
  tool_call_id: call-upper
```

Runtime 先记录：

```text
AssistantResponseRecorded
RuntimeDecisionRecorded
CapabilitySelectionRecorded(
  name="upper",
  version="1",
  resolved=true,
)
```

然后才进入 Tool 管线：

```text
ToolCallRequested
ToolCallStarted
upper handler 执行
ToolCallCompleted
ToolResultRecorded
```

### 第四步：结果返回下一轮模型

Tool Result 会进入 canonical messages：

```json
{
  "role": "tool",
  "tool_call_id": "call-upper",
  "name": "upper",
  "content": {
    "status": "success",
    "output": {"value": "MIXED"}
  }
}
```

Runtime 回到下一轮，再次组装 ContextSnapshot。Fake LLM 看到 Tool Result 后返回：

```text
final_answer: "结果是 MIXED"
```

最后追加：

```text
AssistantResponseRecorded
RuntimeDecisionRecorded
RunCompleted
```

整个过程中没有 Context Provider 直接执行 Tool，也没有 Registry 直接修改 RunState。

## 12. 异常和边界情况如何处理

### 12.1 注册同名同版本能力

```text
register(name="search", version="1")
register(name="search", version="1")
                         ↓
                    ValueError
```

这样可以防止新实现静默覆盖旧实现。需要改变不兼容行为时，应注册新版本。

### 12.2 查询时权限或副作用不满足

默认情况下，不满足条件的能力不会进入可用候选：

```text
CapabilityQuery
  ↓
required scope / side effect 检查
  ↓
不满足：不返回
```

如果调用方设置 `include_unavailable=True`，Registry 会返回 `denied` 候选和原因，方便诊断；这不等于允许执行。

### 12.3 模型调用未注册 Tool

```text
模型提出 unknown_tool
  ↓
CapabilitySelectionRecorded(resolved=false)
  ↓
ToolCallRejected(not_found)
  ↓
结构化 Tool Result 写回 messages
```

未注册能力不会执行 Python 代码。

### 12.4 模型调用元数据型 Workflow

Workflow 可以作为元数据注册并被查询，但阶段 2 没有 Workflow Executor。若有人直接发起调用：

```text
解析成功
  ↓
发现 kind != tool 或没有 handler
  ↓
ToolCallRejected(not_executable)
```

这条拒绝保护防止“能被 Registry 找到”被误解为“现在已经能运行”。

### 12.5 Context 预算不足

Provider 按优先级依次进入 Snapshot。预算不足时，低优先级 Provider 被省略：

```text
TranscriptProvider              保留
CapabilityCatalogProvider       预算不足，被省略
```

如果连 Transcript 也被省略，Snapshot 会保留空的 `messages`，不会从 RunState 隐式复制消息回来。这样事件和实际发送给模型的内容是一致的。

### 12.6 空 Provider 集合

显式传入 `providers=[]` 表示调用方确实不想使用任何 Provider，不会自动恢复默认 Provider。只有完全省略 `providers` 参数时，Assembler 才使用阶段 2 的两个默认 Provider。

## 13. 如何运行阶段 2 测试

在项目目录执行：

```powershell
cd D:\LLM\RentalMindAgentPy
python -m pytest -q -W error
python -m compileall -q src tests
```

当前阶段 2 的预期结果：

```text
21 passed
```

如果测试失败，优先根据失败类别定位：

| 失败位置 | 优先检查什么 |
|---|---|
| `tests/capabilities` | Registry 的版本、过滤或执行边界 |
| `tests/context` | Provider 顺序、预算或 Snapshot 是否偷补内容 |
| `tests/runtime` | Runtime 是否绕过 Registry，或事件顺序是否改变 |
| `test_reducer_replay` | 新增事件是否仍能被 Reducer 合法回放 |

## 14. 阶段 2 目标一致性检查

| 阶段 2 目标 | 检查结果 | 证据 |
|---|---|---|
| 统一能力注册入口 | 已满足 | `CapabilityRegistry` 是唯一存储；`ToolRegistry` 只是别名 |
| Tool 与未来 Workflow 共用元数据外壳 | 已满足 | `ToolSpec` 继承 `CapabilitySpec` |
| 能力可查询、可解析、可按约束过滤 | 已满足 | `resolve()`、`query()`、版本排序和候选可用性 |
| Context 不再写死具体 Tool 菜单 | 已满足 | `CapabilityCatalogProvider` 从 Registry 动态生成 Schema |
| Context 来源可组合 | 已满足 | `ContextProvider` 协议、Provider 注入和 Assembler |
| Context 预算可观察 | 已满足 | `omitted_providers`、`estimated_tokens` 和相关测试 |
| Runtime 仍是唯一执行控制中心 | 已满足 | Provider/Registry/Tool 都不推进 RunState |
| 工具结果仍正确回到下一轮模型 | 已满足 | Runtime 集成测试和原有 happy path 测试 |
| 元数据型 Workflow 不被误执行 | 已满足 | `not_executable` 执行前拒绝及测试 |
| 不提前实现业务、意图和规划 | 已满足 | 当前代码和测试均不包含业务 Tool、Intent 或 Plan Compiler |

阶段 2 的实现与指定目标一致。需要特别说明的是：它只完成“能力注册和上下文基础设施”，没有声称已经实现 Workflow 执行、意图识别或多意图规划。

## 15. 阶段 2 完成标准

阶段 2 完成意味着：

- 能力只有一个注册和解析入口；
- Tool 元数据不再与未来能力类型分裂；
- 模型看到的 Tool Schema 来自 Registry，而不是 Runtime 中的写死菜单；
- Context 来自可组合 Provider，并能在预算不足时确定性省略；
- Snapshot 被省略的内容不会被隐式补回；
- 模型选择能力和 Registry 解析结果都有 Event；
- 非 Tool 能力不会进入 Tool 执行函数；
- Tool Result 仍然通过 canonical messages 回到下一轮模型；
- 阶段 1 的状态、事件、预算和回放行为没有被破坏；
- 没有新增第二个 Runtime、第二份 RunState 或第二套 Agent Loop。

## 16. 下一阶段会改变什么

下一阶段可以在当前边界上继续增加：

1. 真实 LLM Adapter；
2. 基于 Runtime 的请求复杂度判断；
3. 只在多目标、多步骤请求中启用 Request Understanding 和 Plan Compiler；
4. 第一个真正的业务 Tool；
5. 在不复制 Agent Loop 的前提下接入受约束的 Workflow。

下一阶段仍然不能把意图识别、Workflow 或业务模块变成新的控制中心。它们必须返回结构化结果，由 Runtime 重新进入统一的事件、权限、预算和终止管线。
