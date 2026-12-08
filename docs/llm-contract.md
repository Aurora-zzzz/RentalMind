# LLM Adapter Contract

**状态：阶段 4 已实现 DeepSeek Anthropic-compatible Adapter 与有界请求理解；阶段 5C 的 Memory 默认实现不调用记忆 LLM**

本文件定义 Runtime 与 LLM Provider 之间的边界。Runtime 只认识 canonical messages、ContextSnapshot 和 AgentAction；具体 Provider 的 HTTP、鉴权、消息格式和响应结构都必须停留在 Adapter 内部。

## 1. 组件职责

```text
Runtime
  -> canonical messages + ContextSnapshot
  -> LLM Adapter
  -> Provider API
  <- Provider response
  <- LLM Adapter 转换为 ModelResponse
  -> Runtime 校验 AgentAction 并决定继续/结束
```

### Runtime

Runtime 负责：

- 创建本轮模型调用输入；
- 提供 canonical messages 和工具 Schema；
- 接受或拒绝 Adapter 返回的 `AgentAction`；
- 追加 Model 事件；
- 决定是否调用 Tool、继续下一轮或终止 Run。

Runtime 不负责：

- 拼接 Anthropic/OpenAI/DeepSeek 私有消息格式；
- 读取 Provider 原始 JSON 的字段；
- 执行 HTTP 请求；
- 从文本中猜测 Tool Call。

### LLM Adapter

Adapter 负责：

- canonical message -> Provider message；
- ContextSnapshot Tool Schema -> Provider Tool Schema；
- 发送请求和处理 HTTP/网络异常；
- Provider response -> canonical `ModelResponse`；
- 把 Provider 失败归一化为 Adapter Error。

Adapter 不负责：

- 修改 RunState；
- 追加 Event Log；
- 执行 Tool；
- 决定是否重试 Tool；
- 创建第二套 Agent Loop。

## 2. Canonical 请求

当前 Runtime 通过 `LLMClient.respond()` 发送：

```text
messages: tuple[Message, ...]
context: ContextSnapshot
options?: dict
```

`ContextSnapshot` 中最重要的两个字段是：

- `messages`：canonical transcript；
- `tool_schemas`：当前 Provider 可见的可执行 Tool Schema。

Runtime 不把 Registry 对象、Tool handler、RunState 或 EventLog 传给 Adapter。

## 3. Canonical 响应

Adapter 必须返回：

```text
ModelResponse
  action: AgentAction
  raw?: object
  finish_reason?: str
  usage?: ModelUsage
  provider_metadata?: object
```

`action` 必须是以下之一：

```text
final_answer
call_capability
ask_user
stop
```

阶段 3 的真实 Provider 主要产生 `final_answer` 或 `call_capability`。Runtime 仍然负责最终校验，Adapter 不能假设模型响应一定合法。

## 4. DeepSeek Anthropic-compatible Adapter

阶段 3 使用 DeepSeek 的 Anthropic-compatible Messages API。当前项目 `.env` 使用：

```text
ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic
ANTHROPIC_MODEL=deepseek-flash
ANTHROPIC_API_KEY=<secret>
```

Adapter 会请求：

```text
{base_url}/v1/messages
```

并发送：

```text
content-type: application/json
x-api-key: <secret>
anthropic-version: 2023-06-01
```

配置读取顺序为：

```text
API Key:
  DEEPSEEK_API_KEY
  ANTHROPIC_API_KEY
  ANTHROPIC_AUTH_TOKEN

Base URL:
  DEEPSEEK_BASE_URL
  ANTHROPIC_BASE_URL

Model:
  DEEPSEEK_MODEL
  ANTHROPIC_MODEL
```

如果环境变量未提供，Adapter 会读取项目目录下 `.env`，但不会把 API Key 写入日志、ModelResponse、事件或异常文本。

## 5. 消息转换规则

### system

canonical `system` message 会从普通 messages 中移出，合并到 Anthropic 请求的 `system` 字段。

### user

canonical `user` message 映射为 Anthropic `user` message。

### assistant 普通回答

映射为 Anthropic `assistant` 的 text block。

### assistant Tool Call

```text
ToolCall(id, name, arguments)
  -> {
       type: "tool_use",
       id,
       name,
       input: arguments
     }
```

### tool result

Runtime 的 canonical `tool` message 映射为 Anthropic 的 `user` message，其中包含：

```text
{
  type: "tool_result",
  tool_use_id: canonical tool_call_id,
  content: JSON result
}
```

`tool_call_id` 不能丢失，否则 Provider 无法把结果和对应 Tool Call 关联起来。

## 6. Provider 响应转换规则

### text block

一个或多个 text block 合并为：

```text
AgentAction.final_answer(joined_text)
```

### tool_use block

转换为：

```text
AgentAction.call_capability(
  ToolCall(id, name, input)
)
```

如果 Provider 返回多个 Tool Call，Adapter 可以完整转换为多个 `ToolCall`，但当前 Runtime MVP 会在 `_validate_action()` 阶段拒绝，因为阶段 3 仍保持每轮一个 Tool Call 的限制。

### thinking block

DeepSeek 可能返回 `thinking` 或 `redacted_thinking` block。Adapter 会忽略这些内部推理块，不把它们放入 canonical assistant message、Event Log 或用户输出；只有可见的 text 和 tool_use 才能影响 Runtime。

### 非法响应

以下情况必须产生 `ProviderResponseError`：

- `content` 不是数组；
- block 不是对象；
- text block 没有字符串 `text`；
- tool_use 缺少 id 或 name；
- tool_use 的 input 不是对象；
- 响应没有 text 或 tool_use。

Runtime 会把它们转换为：

```text
ModelProtocolError
RunFailed
```

## 7. 错误边界

```text
缺少 API Key / 配置错误
  -> LLMConfigurationError

HTTP 4xx/5xx、超时、网络错误
  -> ProviderRequestError

返回 JSON 但结构不符合协议
  -> ProviderResponseError

Runtime 收到 ModelResponse 后发现 AgentAction 非法
  -> ModelProtocolError
```

错误中不得包含完整 API Key。Provider 原始响应只放在内存中的 `raw` 字段，是否持久化由未来隐私策略决定。

## 8. 阶段 3 的安全边界

1. API Key 只从环境变量或 `.env` 读取；
2. API Key 不进入 Event Log、canonical messages 或用户输出；
3. Adapter 不接收 Tool handler；
4. Adapter 不执行任何 Tool；
5. Provider 不能直接改变 RunState；
6. Provider 返回的 Tool Call 必须重新进入 Runtime Registry/Policy 管线；
7. Provider 失败不能静默当成最终答案；
8. 真实 API 调用必须受 timeout 限制。

## 9. 阶段 3 非目标

阶段 3 不实现：

- 意图识别和多意图识别；
- Intent Cache；
- Plan Compiler；
- urgency；
- 领域 Tool 或 Workflow；
- 流式响应；
- 长期记忆、RAG、数据库和多 Agent。

## 10. 阶段 4 请求理解调用

请求理解不是另一种 Agent Runtime，而是 Runtime 在复杂度门控通过后最多发起的一次结构化模型调用。它复用相同的 `LLMClient`，但使用空的 `tool_schemas` 和专用 system instruction，只允许返回一个 JSON `IntentSet`。

```text
ComplexityDecision.needs_understanding
  -> LLMRequestUnderstanding
  -> LLMClient.respond (one call, no tools)
  -> final_answer text containing JSON
  -> IntentSet.from_dict
  -> Runtime records RequestUnderstandingCompleted
```

如果模型返回 Tool Call、空文本、非法 JSON 或 Schema 不合法，理解调用失败；Runtime 不猜测结果，也不把它写成用户消息。普通单目标请求不会进入这个分支。离线默认实现 `RuleBasedRequestUnderstanding` 不调用模型，只生成低置信度、可审计的基线假设。

该一次性调用仍由 Runtime 的总体超时和失败处理约束；理解器自身不能重试模型、执行工具、写 Memory 或开启第二套循环。

## 11. 阶段 5A/5C Memory LLM 边界

阶段 5A 只冻结后续摘要和候选记忆提取的边界；阶段 5C 的默认摘要器和候选提取器使用确定性实现，不调用真实 Memory LLM。

未来替换为 LLM 的 `SummaryCompactor`、`MemoryCandidateExtractor` 可以复用现有 `LLMClient`，但每次调用必须满足：

1. 一次调用只完成一个摘要或提取任务；
2. 不传入业务 Tool Schema；
3. 有独立的 token 上限和 timeout；
4. 输出必须通过对应的数据模型 Schema 校验；
5. 失败时返回结构化失败，不把原始输出直接写入 Memory；
6. 不修改 RunState、canonical messages 或 Event Log；
7. 不创建第二个 Runtime 或隐藏的 Agent Loop。

记忆读取本身不需要 LLM。Working/Summary/Profile/Episodic 的读取范围由 `MemoryQueryPolicy` 和 `MemoryQueryPlan` 决定；模型只可以在后续受约束的摘要或候选提取阶段参与。
