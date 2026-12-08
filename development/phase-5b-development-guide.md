# 阶段 5B 开发说明：四层 Memory 只读链路

阶段 5B 把阶段 5A 的“接口”接到真实后端适配器上，但只实现读取，不实现长期记忆写入。

## 1. 这一步完成什么

```text
Runtime
  -> MemoryQuery
  -> MemoryQueryPolicy
  -> MemoryReader
  -> Redis/Chroma Store
  -> MemoryReadResult
  -> MemoryContextProvider
  -> ContextAssembler
  -> LLM
```

Runtime 在一次 Run 中只读取一次 Memory。后续模型轮次复用相同的读取结果，避免每一轮都重新检索造成上下文不稳定。

## 2. Redis 保存什么

`RedisWorkingMemoryStore` 负责当前会话的最近消息。

`RedisSummaryMemoryStore` 负责当前会话的版本化摘要。

两者都有独立的 key、TTL 和读取接口。它们不会直接修改 RunState。

## 3. Chroma 保存什么

`ChromaProfileStore` 按 `user_id` 精确读取用户画像。

`ChromaEpisodicStore` 使用 user/session/listing 等 metadata 过滤历史事件，并在允许的范围内执行语义查询。

普通请求的 Episodic scope 是 `none`，因此不会自动检索所有历史。

## 4. 为什么要有 MemoryQueryPolicy

Store 只知道“怎么查”，不知道“本次是否允许查”。

`DefaultMemoryQueryPolicy` 根据请求内容生成 `MemoryQueryPlan`，明确：

- 是否读取 Working；
- 是否读取 Summary；
- 是否读取 Profile；
- Episodic 的 scope；
- listing_id 等过滤条件；
- 最大返回数量；
- 本次读取原因。

这样“是否召回历史”不会藏在 Redis 或 Chroma 代码里。

## 5. 为什么 MemoryContextProvider 不自己查数据库

Runtime 先调用 `MemoryReader`，拿到不可变 `MemoryReadResult`，再交给 Provider。

Provider 只做格式转换：

```text
MemoryReadResult -> advisory system message -> ContextAssembler
```

这样 Provider 没有隐藏 I/O，也不会在 ContextAssembler 内部启动新的执行流程。

## 6. 本阶段没有做什么

阶段 5B 不会：

- 把当前消息写回 Working Memory；
- 生成 Summary；
- 提取 Profile 候选；
- 记录 Episodic 事件；
- 调用 DeepSeek 做记忆提取；
- 实现 MemoryWriter。

这些属于阶段 5C。

## 7. 测试方式

默认测试使用 Fake Store 或注入的兼容客户端，不要求启动外部服务。

```text
python -m pytest -q
```

真实 Redis/Chroma 的连接测试需要后续单独标记为 integration test，不能让默认单元测试依赖本地服务。
