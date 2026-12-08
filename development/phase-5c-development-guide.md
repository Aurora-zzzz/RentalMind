# 阶段 5C 开发说明：Run 结束后的 Memory 写入闭环

阶段 5C 的目标不是把 Memory 变成第二个 Agent，而是让一次 Run 结束后，四层 Memory 有一条清楚、可测试、可降级的写入链路。

## 1. 这一阶段解决什么问题

阶段 5B 已经可以读取 Memory，但如果没有写入，下一次 Run 永远看不到新的会话内容、摘要、偏好或历史事件。

本阶段补上下面这条单向链路：

```text
Run 结束
  -> Runtime 构造 MemoryWriteRequest
  -> MemoryWriter
  -> Working 写入
  -> 必要时 Summary 压缩
  -> 候选提取与合并
  -> Profile/Episodic 写入
  -> MemoryWriteResult
  -> Runtime 追加审计事件
```

MemoryWriter 只负责派生数据写入，不能重新调用模型主循环、调用业务 Tool、修改 RunState 或直接写 Event Log。

## 2. 新增文件的作用

### `src/rentalmind/memory/compaction.py`

提供 `DeterministicSummaryCompactor`。它把当前会话的 WorkingTurn 拼成有长度上限的 `SessionSummary`，并维护版本、覆盖事件序号和来源事件 ID。

它是默认的确定性实现。以后如果需要使用 DeepSeek，只需替换这个接口实现，不需要改 Runtime 主循环。

### `src/rentalmind/memory/extraction.py`

提供 `RuleBasedMemoryCandidateExtractor`。它只提取带有“以后、长期”等明确表达的稳定偏好，以及明确的选择/拒绝事件。

普通一次性约束不会自动写进用户画像，避免把“这次预算 5000”误存成永久偏好。

### `src/rentalmind/memory/consolidation.py`

提供 `DefaultMemoryConsolidator`。它负责置信度、敏感信息、重复候选和重复偏好过滤，但不访问数据库。

### `src/rentalmind/memory/writer.py`

提供 `DefaultMemoryWriter`，是 5C 的唯一写入编排器：

1. 追加 Working；
2. 达到阈值时读取旧 Summary；
3. 先写入新 Summary，成功后才裁剪 Working；
4. 仅对已完成 Run 执行长期候选提取；
5. 分别写入 Profile 和 Episodic；
6. 返回每层状态、数量、错误和审计详情。

### `src/rentalmind/runtime/loop.py`

Runtime 在业务 Run 结束后调用一次 `MemoryWriter`。写入发生在最终回答、失败或终止状态已经确定之后，不参与工具选择。

### `src/rentalmind/runtime/events.py` 和 `reducer.py`

增加 Memory 写入完成、失败以及 Summary/Profile/Episodic 层级事件。它们只记录事实，不把 Memory 内容复制到 RunState。

## 3. 为什么 Summary 写成功后才能裁剪 Working

如果先删除旧 Working，再发现摘要失败，会造成信息丢失。因此顺序必须固定为：

```text
读取 Working
  -> 生成 Summary
  -> Summary upsert 成功
  -> Working trim
```

任何一步失败都会保留已有 Working，至少保证原始近期消息仍可恢复。

## 4. 为什么只有完成的 Run 才写长期记忆

失败、终止或等待用户的 Run 可能只包含中间状态。5C 仍然可以把它们追加到 Working，方便继续会话，但不会把未确认内容自动写入 Profile 或 Episodic。

## 5. 事件如何回到 Runtime

MemoryWriter 不持有 EventLog。它只返回 `MemoryWriteResult`，由 Runtime 追加：

- `MemoryWriteCompleted` 或 `MemoryWriteFailed`；
- `MemorySummaryUpdated`；
- `MemoryProfileUpdated`；
- `MemoryEpisodicRecorded`。

这样 Runtime 仍然是唯一的状态推进者和规范事件写入者。

## 6. 测试方式

5C 测试使用 Fake Store，不要求启动 Redis 或 Chroma：

```text
python -m pytest -q
```

重点验收：

- Working 可以写入并保留数量上限；
- Summary 达到阈值才压缩，且摘要成功后才裁剪 Working；
- 稳定偏好和历史决策会生成候选并经过合并；
- 非完成 Run 不写 Profile/Episodic；
- 单层失败只影响该层；
- Runtime 在业务 Run 结束后追加写入事件，业务结果不被覆盖。

