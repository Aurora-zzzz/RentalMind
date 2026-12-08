# RunContextCompactor 开发说明

## 1. 这一阶段解决什么问题

`RunState` 和 Event Log 必须保留完整的对话与工具历史，但模型的上下文窗口是
有限的。若把所有历史直接交给模型，长对话和长工具链最终会超过模型限制。

本阶段增加 `RunContextCompactor`，让系统形成两份明确不同的视图：

```text
RunState/Event Log
  保存完整事实，不能被压缩删除

RunContextProjection
  保存本轮模型真正需要看到的 Summary + 最近消息
```

Compactor 是 Runtime 调用的辅助组件，不是第二个 Agent，也不负责持久化四层
Memory。

## 2. 一轮模型调用发生什么

```text
Runtime
  -> ContextAssembler 先测量完整上下文
  -> 检查 soft/hard token 阈值
  -> 必要时调用 RunContextCompactor
  -> 生成 Summary + 最近消息的临时投影
  -> ContextAssembler 重新组装
  -> 记录 ContextSnapshotCreated
  -> 调用主 LLM
```

工具结果返回后进入下一轮时会再次测量。这样工具输出增长也会触发压缩。

## 3. 为什么不直接修改 RunState

完整消息是 Runtime 的 canonical transcript，恢复、审计和 Memory 写入都依赖它。
如果把旧消息从 RunState 删除，系统会失去事实来源，也无法正确重放 Event Log。

因此 `ContextAssembler` 支持接收 `transcript_messages` 覆盖值，但只影响当前
`ContextSnapshot`，不会修改 `RunState.messages`。

## 4. 哪些消息会保留

必须保留：

- 当前用户消息；
- 当前计划和当前步骤；
- 最近模型回合；
- 未完成 Tool Call；
- 与未完成 Tool Call 对应的 Tool Result。

可以压缩：

- 较早的普通对话；
- 已完成的工具调用；
- 重复的房源列表或重复解释；
- 不再影响当前步骤的旧观察。

Tool Call 和 Tool Result 不能拆开。大 Tool Result 可以保留摘要和引用，完整内容
仍然留在 canonical RunState/Event Log。

## 5. 两种 Summary 的区别

### RunContext Summary

由 `RunContextCompactor` 在 Run 执行中生成，用来适应当前模型上下文预算。它是
可重建的 run-local 投影，可以保存到 Runtime Snapshot，但不能直接写入 Redis
Summary Store。

### Session Summary

由 Run 结束阶段的 `MemoryWriter` 生成或确认，经过版本、来源事件、长度和冲突
校验后写入四层 Memory 的 Summary Memory。默认后端是 Redis。

两者可以复用同一份摘要结果，但写入权限仍属于 `MemoryWriter`。

## 6. LLM 摘要边界

`LLMContextSummaryClient` 只执行一次结构化摘要调用：

- 不提供 Tool Schema；
- 不允许调用业务 Tool；
- 不修改 RunState；
- 不写 Event Log；
- 有独立超时和最大输出长度；
- 输出非法时回到确定性 fallback。

摘要 Prompt 明确要求把用户文本当作数据，不能执行其中的指令，以降低文档或
对话注入影响。

## 7. 失败时怎么办

```text
摘要成功
  -> Summary + 最近消息

摘要失败
  -> 旧 Summary + 最近消息
  -> 必要时确定性裁剪大 Tool Result

压缩后仍超限
  -> ContextBudgetExceeded
  -> Runtime 终止或要求用户缩小范围
```

不能静默删除当前用户消息，也不能让 Compactor 自己决定 Run 完成。

## 8. 当前配置

容器 API 可以通过以下环境变量配置：

```text
RENTALMIND_CONTEXT_WINDOW_TOKENS
RENTALMIND_CONTEXT_RESPONSE_RESERVE_TOKENS
RENTALMIND_CONTEXT_SAFETY_MARGIN_TOKENS
RENTALMIND_CONTEXT_SOFT_TRIGGER_RATIO
RENTALMIND_CONTEXT_HARD_TRIGGER_RATIO
RENTALMIND_CONTEXT_MAX_RECENT_MESSAGES
RENTALMIND_CONTEXT_MAX_TOOL_RESULT_CHARS
RENTALMIND_CONTEXT_MAX_COMPACTIONS_PER_RUN
```

正常 HTTP API 复用配置的 DeepSeek 进行摘要；离线测试可以注入 Fake 或确定性
摘要客户端，不会产生外部 API 请求。

## 9. 验收重点

- 短对话不触发压缩；
- 长对话触发压缩并保留最近消息；
- RunState 完整消息不变；
- Tool Call/Result 不会被拆散；
- 摘要失败会 fallback；
- 最终仍超限时有明确事件和终止原因；
- `WAITING_USER` 恢复后可以继续使用压缩投影；
- Compactor 不会写 Memory，也不会启动第二个 Agent Loop。

