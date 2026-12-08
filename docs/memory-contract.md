# Memory Contract

**状态：阶段 5E 的 Redis/Chroma 只读适配、Run 结束写入、层级审计、真实容器集成和可替换语义 Episodic 检索已完成；阶段 6 的房源 Tool 通过既有 Memory 边界运行。**

本文件定义 RentalMindAgentPy 的四层记忆边界。它只规定记忆是什么、谁可以读取或写入，以及记忆如何回到 Runtime 上下文；不规定某个数据库 SDK 的调用细节。

## 1. 四层记忆

| 层级 | 目的 | 默认存储 | 默认读取方式 | 典型写入时机 |
|---|---|---|---|---|
| Working Memory | 当前会话最近消息 | Redis List | 按 `user_id + session_id` 直接读取 | 每次 Run 结束或消息落盘时 |
| Summary Memory | 当前会话的压缩摘要 | Redis String/Hash | 按 `user_id + session_id` 直接读取 | Working 达到压缩阈值后 |
| User Profile | 跨会话稳定偏好和实体 | Chroma Profile collection | 按 `user_id` 精确读取 | Run 完成后的候选记忆审核后 |
| Episodic Memory | 历史决策和历史事件 | Chroma Episodic collection | scope + metadata 过滤 + 语义检索 | 已确认的决策/事件完成后 |

四层记忆不是四个独立 Agent，也不是四份可以互相覆盖的当前状态。它们是不同生命周期的派生数据。

## 2. 权威性和所有权

```text
当前 Run 的事实       -> RunState
已经发生的 Runtime 事实 -> Event Log
当前会话恢复快照       -> Session Snapshot
历史/长期记忆          -> Memory Store
本轮模型上下文         -> ContextSnapshot
```

规则：

1. `RunState` 是当前 Run 的唯一权威状态；Memory 不能直接修改它。
2. Runtime 是唯一可以推进 `RunState`、追加规范 Event 的组件。
3. Memory Store 是派生存储，不能被当成当前决策状态使用。
4. `SessionSnapshot` 是 Event Log 的恢复投影，不是 Memory Store 的替代品。
5. `ContextSnapshot` 是本轮临时上下文，不会自动写回 Memory。
6. 同一事实发生冲突时，当前用户消息和当前 `RunState` 优先于所有历史记忆。

## 3. Working Memory

Working Memory 保存当前会话的近期 `WorkingTurn`，包括角色、内容、时间和来源事件 ID。

约束：

- 必须有最大条数和 TTL；
- 超过压缩阈值时先生成有效 Summary，再删除或裁剪旧消息；
- Summary 生成失败时不得删除原始 Working Memory；
- Working Memory 不是长期画像，不得自动写入 Profile；
- Working Memory 不得替代 Runtime 的 canonical transcript。

## 4. Summary Memory

Summary Memory 保存带版本的 `SessionSummary`，至少包含：

```text
session_id
summary
version
covered_event_seq
updated_at
source_event_ids[]
```

Summary 是当前会话的压缩投影，不是历史事件索引。Summary 压缩完成后不能自动生成 Episodic Memory；只有经过候选提取和写入策略确认的事件才能进入 Episodic。

## 5. User Profile

Profile 保存稳定的用户偏好和长期实体。MVP 允许一个用户一个版本化文档，通过固定 ID 精确读取；不允许跨用户向量检索。

只有满足以下条件的候选才可以进入 Profile：

- 用户明确表达长期或稳定倾向；
- 内容不是一次性任务约束；
- 内容不是当前房源的临时决策；
- 内容不包含禁止持久化的敏感信息；
- 候选通过 Schema、置信度、去重和冲突检查。

例如“这次预算不超过 5000”默认是当前 Run 约束；“以后都不考虑顶楼”才可能成为 Profile 候选。

## 6. Episodic Memory

Episodic Memory 保存结构化事件，不保存整段原始对话。事件可以包含房源决策、用户明确接受/拒绝的方案及其短原因。

每次查询必须经过 `MemoryQueryPlan`，至少明确：

```text
episodic_scope: none | session | user
filters: user_id / session_id / listing_id / event_type ...
max_episodic_items
reason
```

默认行为：

- 普通单目标请求不召回跨会话 Episodic；
- 当前 Run 的决策由 RunState/DecisionState 负责；
- 用户明确询问历史时才允许扩大到 `user` 范围；
- 无法确定范围时不进行全量历史召回；
- 查询失败不能退化为读取所有用户历史。

## 7. 读取契约

读取链路是：

```text
Runtime 的只读状态视图
  -> MemoryQuery
  -> MemoryQueryPolicy
  -> MemoryQueryPlan
  -> 四层 Store
  -> MemoryReadResult
  -> MemoryContextProvider
  -> ContextAssembler
  -> LLM
```

`MemoryQueryPolicy` 只负责决定“允许读取什么”，不执行 I/O。`MemoryReader` 负责按计划读取并逐层降级。`MemoryContextProvider` 只负责把结果转换成 `ContextBlock`，不能自行访问 Redis/Chroma，也不能拼接第二套 Agent Prompt。

一次 Run 默认只读取一次 Memory。后续模型轮次复用同一个不可变 `MemoryReadResult`，避免每轮重复召回造成不稳定上下文。

## 8. 写入契约

写入链路是：

```text
Run 结束
  -> MemoryWriteRequest
  -> Working 写入
  -> 必要时 Summary 压缩
  -> 候选 Profile/Episodic 提取
  -> Policy 过滤
  -> 去重/冲突处理
  -> Redis/Chroma 持久化
```

候选提取器、摘要器和合并器可以使用一次受约束的 LLM 调用，但它们不能：

- 调用业务 Tool；
- 修改 RunState；
- 直接写 Event Log；
- 创建另一个 Runtime 或 Agent Loop；
- 把非法输出直接持久化。

Runtime 负责把写入结果转换为 Memory 生命周期事件。Memory 写入失败只影响 Memory 状态，不覆盖已经生成的业务回答。

### 8.1 RunContext Summary 与 Session Summary 的区别

长 Run 期间，`RunContextCompactor` 可以生成一个 run-local rolling summary，
用于让当前模型回合适应上下文窗口。它是临时上下文投影，不属于四层 Memory，
也不能自行写入 Store。

Run 进入终态后，`MemoryWriter` 才根据完整 Run/Event Log、Working Memory 和可复用
的 rolling summary 生成 `SessionSummary`，执行版本、来源事件、长度和冲突校验，
再写入 Summary Memory（默认 Redis）。因此：

```text
RunContextCompactor -> 当前 Run 的上下文投影
MemoryWriter        -> 持久化的 Session Summary
```

两者可以复用摘要结果，但写入权限只属于 `MemoryWriter`；前者不能成为第二个
MemoryWriter 或第二个 Runtime。

## 9. 数据模型边界

Working Turn、Session Summary、Profile Document 和 Episodic Event 使用不同的数据模型，不强行合并成一个通用文本记录。

它们可以共享以下元信息：

```text
source_event_id
created_at / updated_at
version
status
confidence
```

但每种记忆的有效期、查询方式和冲突规则必须由对应层级负责。

## 10. 阶段 5A 的范围

阶段 5A 只完成：

- 四层记忆数据模型；
- Store、Reader、Writer、Extractor、Compactor、Consolidator 接口；
- MemoryConfig；
- `RunState.user_id`；
- 本契约文档。

阶段 5A 不完成：

- Redis 连接；
- Chroma 连接；
- Memory Provider 接入 ContextAssembler；
- Runtime Memory Read/Write Hook；
- 真实 Profile/Episodic 提取；
- 数据库迁移或业务代码。

## 11. 阶段 5B 的只读实现（历史阶段边界）

阶段 5B 已将本契约的一部分落地为代码：

- `RedisWorkingMemoryStore` 和 `RedisSummaryMemoryStore`；
- `ChromaProfileStore` 和 `ChromaEpisodicStore`；
- `DefaultMemoryQueryPolicy`；
- `DefaultMemoryReader`；
- `MemoryContextProvider`；
- Runtime 在一次 Run 中读取一次 `MemoryReadResult`，后续模型轮次复用该结果。

真实 Redis/Chroma 依赖是可选的。单元测试通过注入兼容客户端或测试 Store 运行，不要求本机启动外部服务。

在阶段 5B 完成时仍不实现、现已由阶段 5C 补齐的内容包括：

- Working/Summary 的 Runtime 写入；
- Summary 压缩；
- Profile/Episodic 候选提取；
- Profile/Episodic Consolidation；
- MemoryWriter 和 Memory 写入事件。

## 12. 阶段 5C 的写入实现

阶段 5C 将写入契约落地为一个由 Runtime 调用的、没有第二套 Agent Loop 的 `DefaultMemoryWriter`：

```text
Run terminal state
  -> MemoryWriteRequest
  -> Working append
  -> threshold check
  -> SummaryCompactor -> Summary upsert -> Working trim
  -> CandidateExtractor
  -> Consolidator
  -> Profile upsert / Episodic add
  -> MemoryWriteResult
  -> Runtime Memory events
```

当前默认实现是确定性的：

- `DeterministicSummaryCompactor` 只拼接并截断当前会话内容，保证版本、覆盖事件序号和来源事件 ID；
- `RuleBasedMemoryCandidateExtractor` 只识别带有“以后/长期”等明确标记的稳定偏好，以及用户明确的选择/拒绝事件；
- `DefaultMemoryConsolidator` 执行置信度、敏感信息、重复偏好和候选去重检查；
- Profile 和 Episodic 的写入失败按层降级，不覆盖已经生成的业务回答。

阶段 5C 暂不使用记忆专用 LLM。后续可以把摘要器或提取器替换成一次受超时和 Schema 校验约束的 LLM 调用，但不得因此创建新的 Runtime 循环或直接写 Event Log。

## 13. 阶段 5D 的容器复用与隔离

阶段 5D 复用现有 `rentalmind-redis` 和 `rentalmind-chromadb`，但不复用旧项目的 key/collection 作为本项目的事实存储。配置通过三个显式隔离项控制：

```text
MEMORY_NAMESPACE             Redis key 前缀
CHROMA_PROFILE_COLLECTION   用户画像 collection
CHROMA_EPISODIC_COLLECTION  情景记忆 collection
CHROMA_KNOWLEDGE_COLLECTION  租房知识 collection（由阶段 8C 的 Knowledge Store 使用）
```

宿主机验收使用 Redis `127.0.0.1:16379` 和 Chroma `127.0.0.1:18001`；Docker 网络内使用 `redis:6379` 和 `chromadb:8000`。`scripts/check_memory_integration.py` 会读取项目 `.env` 的连接信息，但会将 Docker 内部地址转换为宿主机映射端口，并强制使用一次性测试 namespace/collection。

远程 Chroma 适配器直接使用 0.5.x 服务的 `/api/v1` HTTP 协议，避免在宿主机安装本地 ONNX/HNSW 运行时。5D 的一维中性向量只用于早期连接验收；5E 通过 `EmbeddingProvider` 为 v2 collection 提供固定维度向量和 query embedding。无论 provider 如何替换，都必须保持 `MemoryQueryPlan`、用户边界和 Runtime 读写时机不变。

## 14. 阶段 5E 的 Embedding 契约

`EmbeddingProvider` 只负责：

```text
文本 -> 一个固定维度、有限浮点值的向量
```

它不负责写 Chroma、不负责决定召回范围、不负责修改 Runtime。Store 负责把向量与文档一起持久化，Policy 负责决定是否允许 Episodic 查询，Reader 负责捕获 provider 或 Chroma 失败并降级。

每个向量必须满足：

- 维度等于 `EMBEDDING_DIMENSION`；
- 所有值都是有限浮点数；
- provider/model/version 可审计；
- query 和 document 使用同一 provider 与维度；
- provider 失败不能覆盖已生成的业务回答。

Episodic 的语义查询流程是：

```text
MemoryQueryPlan
  -> user/session 强制过滤
  -> EmbeddingProvider.embed_query
  -> Chroma query_embeddings
  -> top_k / distance threshold
  -> EpisodicEvent
```

Profile 不开放跨用户语义搜索，仍按固定 `profile:{user_id}` ID 精确读取。

### 5E 的 provider 选择

- `hash` 是无模型的确定性测试 provider，不应被描述成预训练语义模型；
- `sentence_transformers`/`bge` 用于本地 BGE 等模型，依赖单独的 `.[memory-embedding-local]`；
- `openai_compatible` 只在显式配置 `EMBEDDING_BASE_URL`、`EMBEDDING_API_KEY` 和模型后启用。

旧项目的 `bge` 环境标签不会自动被当作 DeepSeek API。必须明确选择对应 provider，避免把 Chat LLM 和 Embedding 模型混为一谈。

### 5E 的 collection 版本

5D 的一维测试 collection 与真实高维向量不兼容。5E 默认使用：

```text
rentalmindpy_profile_v2
rentalmindpy_episodic_v2
```

collection 版本变化时新建 collection，不在运行时清空或强行重写旧 collection。迁移由后续明确的离线任务负责。

## 15. 精确范围删除与纠正

`MemoryLifecycleService` 提供显式的生命周期操作，不属于 Runtime 主循环：

- `delete_session(user_id, session_id)` 只删除该用户该会话的 Working/Summary；
- `delete_user(user_id)` 删除该用户的 Working、Summary、Profile 和 Episodic 四层；
- `anonymous`、空用户或空会话范围会被拒绝；
- Redis Working/Summary 维护用户到 session 的辅助索引，保证哈希 key 仍可完整枚举；
- Chroma Profile/Episodic 按精确用户边界删除，Episodic 读取强制过滤 `status=active`；
- 删除失败按层返回错误，不能报告为整体成功；Event Log 仍不可删除，只记录后续生命周期操作。

长期画像纠正仍通过更高版本的 `ProfileDocument` 和显式候选合并完成，候选 LLM
不能直接覆盖已有画像；删除和纠正都不改变当前 RunState 或历史 Runtime 事实。
