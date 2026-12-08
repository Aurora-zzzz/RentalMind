# 阶段 5E 开发说明：真实 Embedding 与语义记忆召回

## 1. 这一阶段解决什么问题

5D 只能证明 Memory 记录可以进入 Redis/Chroma。5E 进一步验证：一条历史事件能否用自然语言查询召回，并且不能越过用户边界。

核心链路是：

```text
事件文本
  -> EmbeddingProvider
  -> 向量
  -> Chroma v2 collection
  -> 查询文本向量化
  -> user/session 过滤
  -> EpisodicEvent
```

## 2. 新增的 EmbeddingProvider

文件：`src/rentalmind/memory/embeddings.py`

它只有向量生成职责，不接触 Redis、Chroma 或 Runtime。当前实现有三种选择：

- `hash`：确定性 lexical vector，适合测试和无模型环境；
- `sentence_transformers`：加载本地 BGE 等模型；
- `openai_compatible`：调用显式配置的 `/embeddings` 服务。

不要把 DeepSeek Chat 地址自动当成 Embedding 地址。Chat 模型和 Embedding 模型是两个不同能力。

## 3. Chroma Store 如何改变

文件：`src/rentalmind/memory/backends/chroma_stores.py`

Profile 写入时附带向量，但读取仍按 `profile:{user_id}` 精确 ID；不会通过向量跨用户搜索。

Episodic 写入时保存事件文本向量。查询时：

1. Policy 先决定是否允许 session/user scope；
2. Store 强制加入 `user_id` 过滤；
3. Query text 经过同一个 EmbeddingProvider；
4. Chroma 接收 `query_embeddings`；
5. 结果受 top-k 和距离阈值限制。

## 4. 为什么使用 v2 collection

5D 测试 collection 是一维向量，不能直接写入新的高维向量。因此 5E 使用：

```text
rentalmindpy_profile_v2
rentalmindpy_episodic_v2
```

旧 collection 不会被清空或覆盖。模型和维度变化时，继续采用新的 collection 版本。

## 5. 配置

```text
EMBEDDING_PROVIDER=hash
EMBEDDING_MODEL=hash-v1
EMBEDDING_DIMENSION=64
EMBEDDING_TIMEOUT_SECONDS=10
```

本地 BGE 示例：

```text
EMBEDDING_PROVIDER=sentence_transformers
EMBEDDING_MODEL=bge-base-zh-v1.5
EMBEDDING_MODEL_PATH=D:\\LLM\\RentalMind\\models\\bge-base-zh-v1.5
EMBEDDING_DIMENSION=768
```

需要额外安装：

```powershell
python -m pip install -e ".[memory-embedding-local]"
```

HTTP Embedding 服务需要配置 `EMBEDDING_BASE_URL`、`EMBEDDING_API_KEY` 和模型名。密钥不会进入 Memory 事件或错误信息。

## 6. 运行验收

基础 Memory 验收：

```powershell
python scripts/check_memory_integration.py
```

5E 语义验收：

```powershell
python scripts/check_memory_semantic.py
```

默认使用 hash provider，写入真实 Chroma v2 collection，并验证：

- 向量写入成功；
- query text 能转换为 query embedding；
- 用户 A 可以召回自己的事件；
- 用户 A 不能召回用户 B 的相似事件；
- 记录清理后不影响旧 collection。

如果要显式测试其他 provider，可以设置 `RENTALMIND_TEST_EMBEDDING_PROVIDER`，但必须保证模型或 HTTP 服务已经可用。

## 7. 本阶段仍然不做什么

- 不改 Runtime 主循环；
- 不增加记忆专用 Agent；
- 不自动把全部对话写入长期记忆；
- 不做 collection 迁移；
- 不实现租赁业务 Tool/Workflow；
- 不保证 `hash` provider 具备预训练模型的语义质量。
