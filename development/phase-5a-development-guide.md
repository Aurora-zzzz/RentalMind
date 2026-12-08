# 阶段 5A 开发说明：四层记忆契约和数据模型

本文只解释阶段 5A。它不是 Redis/Chroma 接入教程，也不会实现真正的记忆读写。

## 1. 这一阶段要解决什么问题

之前 Runtime 只有当前 Run 的消息和工具状态。后续如果直接把 Redis、Chroma、摘要 LLM 和用户画像逻辑塞进一个 `MemoryManager`，组件之间会再次互相耦合。

阶段 5A 先回答四个问题：

1. 四层记忆各自保存什么？
2. Memory 和 RunState/Event Log 的边界是什么？
3. 后续 Redis/Chroma 代码必须实现哪些接口？
4. 记忆读写结果应该以什么结构在组件间传递？

所以本阶段先写“插座”和“数据结构”，后续阶段再接入真实“电器”。

## 2. 四层记忆的分工

```text
Working  -> 当前会话最近消息
Summary  -> 当前会话压缩摘要
Profile  -> 用户跨会话稳定偏好
Episodic -> 历史决策和历史事件
```

Working 和 Summary 是会话上下文；Profile 和 Episodic 是长期语义记忆。

当前 Run 的事实仍然由 `RunState` 管理。比如用户刚说“不要这套房”，先是当前 Run 的事实，不会立即成为长期记忆。

## 3. 新增文件的作用

### `src/rentalmind/memory/models.py`

定义四层记忆的数据结构，以及读取计划、读取结果、写入请求和写入结果。

它不访问任何外部服务。这样 Redis、Chroma、Fake Store 都能使用同一套数据结构。

### `src/rentalmind/memory/contracts.py`

定义后续实现必须遵守的接口，例如：

- Working Store 如何读取最近消息；
- Summary Store 如何读取和更新版本；
- Profile Store 如何按用户精确读取；
- Episodic Store 如何按范围查询；
- Reader 如何返回结果；
- Writer 如何接收一次 Run 的写入请求。

接口只规定能力，不规定数据库 SDK。

### `src/rentalmind/memory/config.py`

集中保存 Redis、Chroma、TTL、数量上限、超时和召回数量等配置。

创建 `MemoryConfig` 不会建立网络连接。真正的连接要等阶段 5B 的后端适配器创建时发生。

### `src/rentalmind/runtime/state.py`

给 `RunState` 增加 `user_id`，因为 Profile 和跨会话 Episodic 都必须知道用户身份。

但不会把四层 Memory 内容放进 `RunState`。否则又会出现两份事实来源。

## 4. 当前阶段故意没有做的事情

阶段 5A 不会：

- 安装或连接 Redis；
- 安装或连接 Chroma；
- 修改 Runtime 主循环；
- 修改 ContextAssembler；
- 让模型看到 Memory；
- 调用 DeepSeek 做摘要或画像提取；
- 写入真实长期记忆。

这些属于阶段 5B 和 5C。

## 5. 阶段 5A 验收方式

应当能够验证：

- 四类模型可以构造和序列化；
- 非法 user_id、版本、置信度和数量会被拒绝；
- `MemoryQueryPlan` 能明确 Episodic 的范围和过滤条件；
- Store 接口不包含修改 RunState 或 Event Log 的方法；
- `MemoryConfig` 可以从环境变量读取，但不会建立连接；
- 阶段 0–4 原有测试全部通过。
