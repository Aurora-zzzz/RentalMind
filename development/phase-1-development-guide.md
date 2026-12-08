# 阶段 1 开发说明：最小 Python Runtime Kernel

本文面向第一次接触 Agent Runtime 的开发者，解释阶段 1 为什么这样做、每一步做了什么、每个文件在整体链条中的作用，以及一次请求如何从输入走到最终回答。

阶段 1 的目标不是做出“会租房的 Agent”，而是先做出一个**不会混乱的 Agent 执行内核**。后续所有租房能力，都必须建立在这个内核之上。

## 1. 阶段 1 到底要解决什么问题

一个最小 Agent 请求至少要完成下面的闭环：

```text
用户消息
  ↓
Runtime 创建一次 Run
  ↓
Fake LLM 决定直接回答或调用 Tool
  ↓
Tool Registry 找到并校验 Tool
  ↓
Tool 执行并返回结构化结果
  ↓
Tool Result 写回模型 messages
  ↓
Fake LLM 读取 Tool Result
  ↓
模型生成最终回答
```

如果这条链条没有先被验证，后面接入真实模型、记忆、RAG、Workflow 后，出了问题就很难判断到底是模型问题、路由问题、上下文问题还是状态问题。

因此阶段 1 只建立一个最小闭环，不实现任何租房业务。

## 2. 阶段 1 不做什么

以下内容明确不属于阶段 1：

- 房源搜索；
- 合同审查；
- 推荐 Workflow；
- 真实 LLM Provider；
- 意图识别；
- Plan Compiler；
- Context Provider；
- Memory、RAG、MCP；
- 数据库、Redis；
- FastAPI；
- 流式响应；
- 多 Agent。

阶段 1 只有一个测试用 Tool。这个 Tool 不是业务能力，只是为了证明 Runtime 能正确调用能力并继续运行。

## 3. 为什么参考 pi-main，但不直接搬 pi-main

本项目是 Python 项目，`pi-main` 是 TypeScript 编码 Agent 项目。阶段 1 没有把 pi-main 当作 Python 依赖，也没有逐文件翻译它。

参考的是它的运行时思想：

- 一个统一的 Agent Loop；
- canonical messages；
- Tool 的准备、校验、执行和结果回写；
- Event 和 Reducer；
- Provider 差异隔离在 LLM Adapter。

| ![image-20261020142154698](C:\Users\Administrator\AppData\Roaming\Typora\typora-user-images\image-20261020142154698.png) | ![image-20261020142204903](C:\Users\Administrator\AppData\Roaming\Typora\typora-user-images\image-20261020142204903.png) |
| ------------------------------------------------------------ | ------------------------------------------------------------ |
| ![image-20261020142216203](C:\Users\Administrator\AppData\Roaming\Typora\typora-user-images\image-20261020142216203.png) | ![image-20261020142259422](C:\Users\Administrator\AppData\Roaming\Typora\typora-user-images\image-20261020142259422.png) |

不迁移 pi-main 的编码专用内容：

- Shell、Git、Worktree；
- TUI；
- 编码文件上下文；
- 编码专用会话压缩；
- Durable Lane；
- 编码工具和插件系统。

因此，阶段 1 可以理解为：**用 Python 写一个 RentalMind 自己的、最小的 pi 风格 Runtime**。

## 4. 三个最重要的概念

Agent 运行时的状态机架构（Event Sourcing 事件溯源模式）

### 4.1 RunState：当前运行的唯一状态

`RunState` 表示某一次请求当前进行到哪里。它包含：

- 当前 Run 的 ID；
- 用户消息；
- canonical messages；
- 当前运行状态；
- 已调用多少次模型和 Tool；
- 失败次数和重试次数；
- 最大循环次数、Tool 预算和超时配置；
- 最终回答或错误。

所有组件都只能读取状态或返回结果。只有 Runtime 接收结果后，才能通过事件和 Reducer 更新状态。

### 4.2 Event Log：已经发生的事实

Event Log 记录：

```text
Run 创建了
模型开始调用了
模型提出了 Tool Call
Tool 开始执行了
Tool 成功或失败了
Tool Result 写回 messages 了
Run 完成或终止了
```

它不是普通日志，而是可以按照顺序重新构造状态的事实记录。

### 4.3 Reducer：把事实应用到状态

Reducer 的工作非常单纯：

```text
旧 RunState + 一个 Event = 新 RunState
```

Reducer 不调用模型、不调用 Tool、不访问数据库，也不做业务决策。这样状态变化就可以被测试和回放。

## 5. 文件结构和逻辑职责

### 5.1 项目配置

#### `pyproject.toml`

定义：

- 项目名称和 Python 版本；
- `src` 目录作为包目录；
- pytest 测试目录；
- 阶段 1 的最小测试依赖。

阶段 1 不依赖真实 LLM SDK、数据库 SDK 或 Agent 框架。

#### `README.md`

说明当前项目只实现 Runtime Kernel，并列出阶段 1 暂不包含的功能。

### 5.2 Runtime 层

#### `src/rentalmind/runtime/messages.py`

定义 Runtime 内部统一使用的消息格式：

```text
- user message 用户消息
- assistant message 模型普通文字回复
- assistant tool call 模型发起的工具调用
- tool result message 工具返回结果
```

这里不直接使用 OpenAI 或 Anthropic 的消息格式。原因是未来可能更换模型 Provider，以后换模型，**只有 adapter 去把这套消息翻译成对应厂商的 API 格式**，runtime 这一层的消息结构不动。

最重要的字段是：

```text
tool_call_id
```

assistant 发出的 Tool Call 和后续 Tool Result 必须使用相同的 ID，否则模型无法知道某个结果对应哪个调用。

#### `src/rentalmind/runtime/actions.py`

定义**模型**可以提出的结构化动作[6]：

```text
- `final_answer`：任务做完，给出最终答案，结束
- `call_capability`：想要调用工具
- `ask_user`：要向用户提问，拿更多信息
- `update_plan`：更新计划（阶段 1 暂时不用，先把接口写好，后面再加功能）
- `retry`：主动重试（阶段 1 不用）
- `stop`：直接停止
```

阶段 1 实际使用的是：

- `final_answer`；
- `call_capability`；
- `ask_user`；
- `stop`。

`update_plan` 和显式的 `retry` 动作只是提前定义接口，复杂行为留到后续阶段。阶段 1 的重试是通过模型下一轮重新提出 Tool Call，并由 Runtime 的重试预算限制实现的。

#### `src/rentalmind/runtime/state.py`

定义：

- `RunStatus`：created 刚创建 /running 运行中 /completed 完成 /failed 失败 /terminated 终止
- `RunLimits`：循环、Tool、失败、重试和超时限制；
- `RunState`：一次运行的全部核心状态；把上面这些、消息列表、计数、id 全部打包在一起，是这一轮任务当前快照。
- `RunResult`：Runtime 对外返回的结果。

它是“当前运行是什么状态”的唯一数据结构。

#### `src/rentalmind/runtime/events.py`

定义 Event 类型和内存 Event Log。事件记录的是【程序运行过程里发生的动作事实】，不是发给大模型看的对话。

主要事件包括：

```text
RunCreated
RunStarted
UserMessageAppended
ContextSnapshotCreated
ModelTurnStarted
ModelCallCompleted
AssistantResponseRecorded
RuntimeDecisionRecorded
ToolCallRequested
ToolCallStarted
ToolCallCompleted
ToolCallFailed
ToolCallRejected
ToolResultRecorded
RetryScheduled
BudgetExceeded
RunCompleted
RunFailed
RunTerminated
```

Event Log 只追加，不修改旧事件。

#### `src/rentalmind/runtime/reducer.py`

这是状态归约器。

输入：旧 RunState + 一条 event 

输出：新 RunState

例如：

```text
ToolCallRequested
  → tool_call_count 加一
  → active_tool_call_ids 增加一个 ID

ToolCallCompleted
  → active_tool_call_ids 移除该 ID

ToolResultRecorded
  → Tool Result Message 加入 transcript

RunCompleted
  → status 改为 completed
```

Reducer 会检查事件是否合法，例如：

- 事件序号是否连续；
- Tool Result 是否对应已知的 Tool Call；
- 已完成的 Run 是否被错误地重新运行；
- Tool Call 是否重复。

#### `src/rentalmind/runtime/context.py`

阶段 1 的最小上下文组装器。

它只做两件事：

1. 提供当前 canonical messages；
2. 提供当前 Tool Registry 的工具 Schema。

<u>这个文件 = 专门把 canonical messages + 工具说明打包</u>，送给 LLM 适配器。

它还没有 Memory、RAG 或 Context Provider。这些将在后续阶段加入。

#### `src/rentalmind/runtime/policy.py`

定义 Tool 调用前的 Policy 接口【工具调用前的**权限校验规则**】，并提供阶段 1 的 `AllowAllPolicy`（只要模型发起工具调用，全都放行，方便测试）。

阶段 1 暂时允许测试工具调用，但接口已经存在，后续可以加入：

- 权限检查（危险操作拦截）；
- 用户确认（必须用户手动确认才能执行）；
- 外部写操作限制（写文件权限管控）；
- 合规规则。

#### `src/rentalmind/runtime/errors.py`

定义 Runtime 层的错误类型，例如模型协议错误和预算超限错误。【统一的报错清单，方便上层捕获异常】

#### ⭐`src/rentalmind/runtime/loop.py`

这是阶段 1 最核心的文件。

它是唯一负责推进 Run 的组件，流程是：

```text
1. 创建 RunState
2. 写入 RunCreated
3. 写入 RunStarted
4. 写入用户消息
5. 检查 deadline 和最大循环次数
6. 组装 ContextSnapshot
7. 调用 Fake LLM
8. 记录 assistant response
9. 记录 RuntimeDecision
10. 如果是最终回答，结束 Run
11. 如果是 Tool Call，进入 Tool Registry
12. 写入 Tool Result Message
13. 检查预算、失败和超时
14. 回到下一轮模型调用
```

没有另一个 `AgentOrchestrator`，也没有多个 Agent 互相调用。

### 5.3 LLM 层【隔离 “调用大模型” 这件事】

#### `src/rentalmind/llm/protocol.py`

定义 LLM 的最小接口：

```text
输入：canonical messages、ContextSnapshot
输出：ModelResponse，其中包含 AgentAction
```

未来接入真实模型时，只需要实现这个接口，并把 Provider 消息转换工作放在 Adapter 内部。

#### `src/rentalmind/llm/fake.py`

提供确定性的 `ScriptedFakeLLM`。

它可以：

- 按顺序返回预设动作；
- 根据当前 messages 动态决定动作；
- 记录自己收到过的每轮 messages。

它不是智能模型，而是一个测试替身。使用 Fake LLM 可以确保测试失败时，问题来自 Runtime，而不是网络、模型随机性或 Provider 差异。

### 5.4 Tool 层

#### `src/rentalmind/tools/spec.py`

定义：

- `ToolSpec`：工具名称、描述、输入 Schema、超时和副作用信息；
- `ToolError`：规范化错误；
- `ToolResult`：规范化成功、失败或拒绝结果；
- `ToolExecutionContext`：Tool 执行时可读取的只读上下文。

Tool 不可以修改 RunState，也不可以写 Event Log。

#### `src/rentalmind/tools/registry.py`

负责：

- 注册 Tool；
- 拒绝重复注册；
- 按名称解析 Tool；
- 向模型提供 Tool Schema。

Runtime 决定调用哪个 Tool，Registry 只负责“能不能找到这个 Tool”。

#### `src/rentalmind/tools/executor.py`

实现统一工具执行管线：

```text
查找 Tool
  ↓
校验参数
  ↓
检查 Policy
  ↓
Runtime 记录 ToolCallStarted
  ↓
执行 Tool
  ↓
处理成功、异常或超时
  ↓
返回 ToolResult
```

执行器不直接修改 Runtime 状态。它只返回结果，由 `runtime/loop.py` 负责生成事件并把结果写回 messages。

### 5.5 测试层

#### `tests/fixtures/test_tools.py`

提供非业务测试工具：

- `echo_tool`：返回输入内容；
- `failing_tool`：主动失败；
- `slow_tool`：模拟超时。

它们不是 RentalMind 领域代码。

#### `tests/fixtures/fake_scripts.py`

提供 Fake LLM 测试脚本辅助函数。

#### `tests/runtime/test_happy_path.py`

验证正常闭环：

```text
第一次模型调用 Tool
  → Tool 成功
  → Tool Result 写入 messages
  → 第二次模型调用看到 Tool Result
  → 模型输出最终答案
```

同时检查完整事件顺序。

#### `tests/runtime/test_message_protocol.py`

验证 assistant Tool Call 和 Tool Result 使用相同的 `tool_call_id`。

#### `tests/runtime/test_tool_errors.py`

验证：

- 参数非法时不会真正启动 Tool；
- Tool 失败会形成结构化错误结果；
- Tool 超时会形成可识别的 retryable 错误；
- 重试次数超过预算后被拒绝。

#### `tests/runtime/test_budgets.py`

验证：

- Tool 预算为零时不会执行 Tool；
- 达到最大模型循环次数后终止；
- 终止后不会继续调用模型。

#### `tests/runtime/test_reducer_replay.py`

验证 Event Log 可以从头交给 Reducer 重放，并恢复出与运行结束时一致的状态。

## 6. 一次正常请求的完整示例

假设用户输入：

```text
say hello
```

### 第一步：创建 Run

Runtime 创建：

```text
RunState(status=created)
```

然后追加：

```text
RunCreated
RunStarted
UserMessageAppended
```

状态变成 `running`。

### 第二步：第一次模型调用

Runtime 创建 ContextSnapshot，把当前消息和 `echo` 的 Schema 交给 Fake LLM。

Fake LLM 返回：

```text
call_capability
  tool_name: echo
  arguments: {"text": "hello"}
  tool_call_id: call-1
```

Runtime 记录 assistant message 和 `RuntimeDecisionRecorded`。

### 第三步：执行 Tool

Runtime 将调用交给 Registry 和 Executor：

```text
ToolCallRequested
ToolCallStarted
echo_tool 执行
ToolCallCompleted
ToolResultRecorded
```

Tool Result Message 类似：

```text
{
  "role": "tool",
  "tool_call_id": "call-1",
  "name": "echo",
  "content": {
    "status": "success",
    "output": {"echo": "hello"}
  }
}
```

### 第四步：第二次模型调用

Runtime 把包含 Tool Result 的完整 messages 再交给 Fake LLM。

Fake LLM 看到 Tool Result 后返回：

```text
final_answer: "done"
```

Runtime 记录：

```text
AssistantResponseRecorded
RuntimeDecisionRecorded
RunCompleted
```

最终返回 `RunResult(status=completed, final_message="done")`。

## 7. 异常请求如何处理

### 参数非法

```text
模型提出 Tool Call
  ↓
Schema 校验失败
  ↓
ToolCallRejected
  ↓
ToolResult(error) 写回 messages
  ↓
模型决定修正或结束
```

Tool 的实际处理函数不会被调用。

### Tool 失败

```text
ToolCallStarted
  ↓
Tool 抛出异常
  ↓
ToolCallFailed
  ↓
ToolResult(error) 写回 messages
  ↓
模型决定结束、换工具或重试
```

Runtime 不会无条件偷偷重试。只有模型下一轮再次提出调用，并且仍未超过重试预算时，才允许再次尝试。

### 超预算

```text
预算检查失败
  ↓
BudgetExceeded
  ↓
RunTerminated
```

终止后不能再调用模型或 Tool。

## 8. 如何运行阶段 1 测试

在项目目录执行：

```powershell
cd D:\LLM\RentalMindAgentPy
python -m pytest -q -W error
```

当前预期结果：

```text
9 passed
```

也可以检查 Python 文件是否可以编译：

```powershell
python -m compileall -q src tests
```

## 9. 阶段 1 完成标准

阶段 1 完成意味着：

- Runtime 可以独立运行；
- 状态只有一个权威来源；
- Tool Result 能进入下一轮模型 messages；
- 模型可以根据 Tool Result 给出最终回答；
- 所有关键过程都有 Event；
- Reducer 可以重放 Event Log；
- 非法参数、Tool 失败、超时、重试超限、Tool 预算和循环预算都有明确行为；
- 项目中没有任何真实租赁业务代码。

阶段 1 完成不意味着已经有完整 Agent 产品。它只是为后续阶段提供一个可验证的执行底座。

## 10. 下一阶段会改变什么

后续阶段才会逐步加入：

1. 真正的 Capability Registry 和动态能力选择；
2. Context Provider；
3. 真实 LLM Adapter；
4. Request Understanding；
5. 多意图 Plan；
6. RentalMind 领域 Tool 和 Workflow；
7. Session、Memory 和持久化。

这些能力都必须接入阶段 1 已经建立的 Runtime Loop，而不是各自重新创建一套 Agent 循环。

