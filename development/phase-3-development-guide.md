# 阶段 3 开发说明：DeepSeek LLM Adapter 与模型协议闭环

本文面向第一次接触 Agent Runtime 的开发者，解释阶段 3 为什么先接入 LLM Adapter、每个文件在请求链条中做什么、真实 DeepSeek 响应如何变成 Runtime 能理解的动作，以及如何安全验证 API 调用。

阶段 3 的目标不是让项目立刻拥有租房业务，而是把阶段 2 的 Fake LLM 替换为一个真实、可控、可测试的模型接入边界。

## 1. 阶段 3 到底解决什么问题

阶段 2 已经解决：

- 能力从 Registry 动态发现；
- Context 从 Provider 组合；
- Runtime 可以驱动 Fake LLM；
- Tool Result 可以回到下一轮模型。

但阶段 2 的模型仍然是测试替身。阶段 3 要验证真实模型链条：

```text
canonical messages
  ↓
DeepSeek Adapter 转换
  ↓
DeepSeek Anthropic-compatible API
  ↓
Adapter 解析 text/tool_use
  ↓
canonical AgentAction
  ↓
Runtime 校验、执行和结束
```

如果没有这一层，Runtime 就会被迫知道具体 Provider 的字段，后面更换模型时会再次混乱。

## 2. 阶段 3 不做什么

以下内容明确不属于阶段 3：

- 意图识别；
- 多意图识别；
- Intent Cache；
- Plan Compiler；
- urgency；
- 租赁领域 Tool；
- 租赁 Workflow；
- 数据库、Redis、RAG、MCP；
- 长期记忆；
- 流式响应；
- 多 Agent。

当前真实模型只负责产生回答或 Tool Call。Runtime 仍然负责接受、拒绝、执行和终止。

## 3. 为什么参考 pi-main，但不直接搬运

阶段 3 参考 pi-main 的核心思想：

- 统一模型调用边界；
- canonical message 与 Provider 格式隔离；
- Tool Call 必须重新回到 Runtime；
- Provider 失败不能改变 Runtime 的状态所有权。

但本项目仍使用 Python 自己的 `Runtime`、`RunState`、Event Log、Reducer 和 Capability Registry。没有迁移 pi-main 的 TypeScript、TUI、Shell、Git 或编码 Agent 专用逻辑。

## 4. 最重要的职责分工

### Runtime

Runtime 决定：

- 什么时候调用模型；
- 把哪些 messages 和 Tool Schema 给模型；
- 是否接受模型动作；
- 是否调用 Tool；
- 是否继续下一轮；
- 是否因错误或预算终止。

### LLM Adapter

Adapter 只负责：

- 把 canonical 输入转换成 Provider 请求；
- 发送请求；
- 把 Provider 响应转换成 `ModelResponse`；
- 把网络和协议错误归一化。

### DeepSeek

DeepSeek 只返回模型结果。它不能访问 RunState、Event Log 或 Tool handler。

### Tool

Tool 仍然只执行一次原子动作。真实模型返回 Tool Call 后，必须重新经过 Registry、Schema、Policy 和 Executor。

## 5. 文件结构和逻辑职责

### 5.1 `src/rentalmind/llm/protocol.py`

定义 Provider 无关的模型协议：

- `ModelUsage`：输入和输出 token 统计；
- `ModelResponse`：canonical `AgentAction`、finish reason、usage 和 Provider 元数据；
- `ModelRequest`：为以后统一传递请求选项预留的数据结构；
- `LLMClient`：Runtime 调用模型的最小接口。

Runtime 只依赖这些类型，不依赖 DeepSeek 的 JSON 字段。

### 5.2 `src/rentalmind/llm/errors.py`

定义三类 Adapter 错误：

```text
LLMConfigurationError
ProviderRequestError
ProviderResponseError
```

它们分别表示配置错误、请求/网络错误和响应格式错误。Runtime 会把模型层异常归一为 `ModelProtocolError` 和 `RunFailed`。

### 5.3 `src/rentalmind/llm/serialization.py`

这是格式转换层，不负责模型决策。

它把：

```text
Message.system
Message.user
Message.assistant(tool_calls)
Message.tool_result
```

转换为 Anthropic-compatible messages，并把 Registry 提供的 Tool Schema 转换为 Provider tools。

特别注意 Tool Result：canonical `tool` 消息会被转换成 Anthropic 的 `user` 消息和 `tool_result` block，但原始 `tool_call_id` 必须保留。

### 5.4 `src/rentalmind/llm/providers/deepseek.py`

这是实际的 DeepSeek Adapter，包含三部分：

#### `DeepSeekConfig`

读取：

```text
DEEPSEEK_API_KEY
ANTHROPIC_API_KEY
ANTHROPIC_AUTH_TOKEN
```

优先级从上到下。Base URL 和模型也支持 DeepSeek 专用变量，并兼容当前 `.env` 中的 Anthropic 变量。

API Key 只用于请求头，不会写入日志、事件或错误文本。

#### `DeepSeekAnthropicAdapter.respond()`

执行：

```text
ContextSnapshot
  -> serialize_anthropic_request
  -> POST /v1/messages
  -> parse_anthropic_response
  -> ModelResponse
```

HTTP 请求通过 `asyncio.to_thread` 执行，不阻塞 Runtime 的异步事件循环，并且受 timeout 限制。

#### `parse_anthropic_response()`

解析：

- text block -> `final_answer`；
- tool_use block -> `call_capability`；
- thinking/redacted_thinking block -> 忽略，不进入 transcript；
- 非法 block -> `ProviderResponseError`。

### 5.5 `src/rentalmind/llm/fake.py`

Fake LLM 继续保留，作用是：

- 不依赖网络测试 Runtime；
- 重现模型协议错误；
- 测试 Tool Result 是否返回下一轮；
- 保证真实 Adapter 接入不会破坏原有 Runtime。

Fake LLM 和 DeepSeek Adapter 使用同一个 `LLMClient` 接口。

### 5.6 `src/rentalmind/runtime/loop.py`

Runtime 的主循环不负责知道 DeepSeek 格式。它只调用：

```python
response = await self.llm.respond(
    messages=context.messages,
    context=context,
)
```

返回后，Runtime 继续使用原有 `_validate_action()`、Event、Registry 和 ToolExecutor。真实模型没有获得额外权限。

### 5.7 `scripts/run_deepseek.py`

这是一个真实 API smoke/demo 入口：

- 从项目 `.env` 读取 DeepSeek 配置；
- 注册一个安全的 `echo` 测试 Tool；
- 运行完整 Runtime；
- 输出最终回答、等待原因或错误。

它不是业务 API，也不代表已经实现租赁功能。

## 6. 一次真实请求的完整链条

运行：

```powershell
python scripts/run_deepseek.py "请把 hello 原样回显"
```

### 第一步：读取配置

Adapter 从环境变量或项目 `.env` 中取得 API Key、Base URL 和模型名。API Key 不会显示到终端。

### 第二步：Runtime 组装上下文

Context Provider 提供：

```text
用户消息
echo Tool Schema
```

Runtime 记录：

```text
ContextSnapshotCreated
CapabilityCandidatesResolved
ModelTurnStarted
```

### 第三步：Adapter 转换请求

canonical Tool Schema 被转换为 Anthropic tools：

```json
{
  "name": "echo",
  "description": "Echo the supplied text",
  "input_schema": {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"]
  }
}
```

### 第四步：DeepSeek 返回结果

如果模型选择 Tool，Provider 返回 `tool_use`：

```json
{
  "type": "tool_use",
  "id": "toolu-1",
  "name": "echo",
  "input": {"text": "hello"}
}
```

Adapter 将它变成：

```text
AgentAction.call_capability(
  ToolCall("toolu-1", "echo", {"text": "hello"})
)
```

### 第五步：Runtime 执行 Tool

Runtime 仍然执行：

```text
CapabilitySelectionRecorded
ToolCallRequested
参数校验
Policy 检查
ToolCallStarted
echo handler
ToolCallCompleted
ToolResultRecorded
```

### 第六步：Tool Result 回到 DeepSeek

第二轮请求会把 canonical Tool Result 转换成 Anthropic `tool_result` block。模型读取结果后返回 text，Adapter 将其变成 `final_answer`，Runtime 完成 Run。

## 7. 错误路径

### 缺少 API Key

```text
DeepSeekConfig.from_env()
  -> LLMConfigurationError
```

不会发起网络请求。

### HTTP 错误或网络超时

```text
urlopen
  -> ProviderRequestError
  -> Runtime ModelProtocolError
  -> RunFailed
```

不会伪造一个最终答案。

### Provider 返回非法 JSON

Adapter 抛出 `ProviderRequestError`，Runtime 失败并记录事件。

### Provider 返回非法内容 block

Adapter 抛出 `ProviderResponseError`，Runtime 失败并记录 `ModelProtocolError`。

### Provider 返回 thinking block

DeepSeek 的内部思考块不是用户可见回答。Adapter 会忽略它们，只保留 text 或 tool_use；不会把内部思考写入 transcript 或 Event Log。

### Provider 返回多个 Tool Call

Adapter 保留完整 Tool Call 列表，当前 Runtime 因阶段 1/2 的 MVP 限制拒绝多调用动作。后续若支持并行调用，应先修改 Runtime 契约和预算模型，不能只放宽 Adapter。

## 8. 测试文件和验收内容

### `tests/llm/test_serialization.py`

验证 canonical messages、system、assistant Tool Call、Tool Result 和 Tool Schema 的转换。

### `tests/llm/test_deepseek_adapter.py`

验证：

- 环境变量读取；
- API Key 不出现在配置 repr；
- 缺少 API Key；
- text 响应；
- tool_use 响应；
- 非法响应；
- 不发真实网络的 Adapter 调用。

### 既有 Runtime 测试

继续验证：

- Tool Result 返回下一轮；
- 参数非法；
- Tool 失败和超时；
- 重试预算；
- 最大循环次数；
- Event Log 回放。

## 9. 如何运行

### 只运行离线测试

```powershell
cd D:\LLM\RentalMindAgentPy
python -m pytest -q -W error
python -m compileall -q src tests scripts
```

### 调用真实 DeepSeek

确认 `.env` 存在有效 API Key 后：

```powershell
python scripts/run_deepseek.py "你好，请直接回答一句话"
```

验证 Tool Loop：

```powershell
python scripts/run_deepseek.py "请使用 echo 工具回显 hello"
```

真实 API 调用会消耗额度，并可能受网络、模型服务和账户状态影响；离线测试不依赖真实 API。

## 10. 阶段 3 完成标准

阶段 3 完成意味着：

- Runtime 可以同时使用 Fake LLM 和 DeepSeek Adapter；
- Runtime 不包含 DeepSeek 私有 JSON 结构；
- canonical messages 和 Tool Schema 可以正确转换；
- text 和 tool_use 可以转换为 canonical AgentAction；
- 网络、配置和协议错误有明确边界；
- API Key 不进入日志、事件和用户回答；
- Tool Call 仍回到 Registry、Policy 和 Executor；
- 多 Tool Call 仍受 Runtime 限制；
- 阶段 1、阶段 2 测试没有被破坏；
- 没有新增第二个 Runtime 或 Provider 自己的 Agent Loop。

## 11. 下一阶段会改变什么

阶段 4 才处理请求复杂度判断和 IntentSet：

```text
普通单目标请求
  -> 直接进入 Runtime 模型回合

多目标、明显依赖、关键歧义
  -> Runtime 触发受约束的 Request Understanding
```

阶段 4 不会因为已经接入真实 LLM，就强制每次请求先调用意图识别模型。
