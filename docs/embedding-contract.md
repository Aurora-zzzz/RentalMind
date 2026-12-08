# Embedding Contract

**状态：阶段 5E 已实现 provider 抽象、向量校验、Chroma v2 写入和 Episodic 语义查询。**

## 1. 目的

Embedding 只解决“文本如何变成可比较的向量”。它不决定什么记忆可以读取，也不拥有 Runtime 状态。

## 2. 接口

```text
EmbeddingProvider
  provider_name
  model_name
  version
  dimension
  embed_documents(texts) -> vectors[]
  embed_query(text) -> vector
```

向量必须是固定维度、有限浮点数。Store 在写入和查询时使用同一个 provider 配置。

## 3. Provider

| provider | 用途 | 是否需要额外模型 |
|---|---|---|
| `hash` | 离线和集成测试 | 否 |
| `sentence_transformers` | 本地 BGE 等真实模型 | 是 |
| `bge` | `sentence_transformers` 的旧配置别名 | 是 |
| `openai_compatible` | 外部 `/embeddings` 服务 | 是 |
| `disabled` | 显式禁止 | 不可用于向量写入/查询 |

`hash` 是稳定 lexical vector，不是预训练语义模型。生产部署应明确选择本地模型或 HTTP Embedding 服务。

## 4. 错误处理

- provider 连接失败：MemoryReader/Writer 捕获并降级；
- 返回维度错误：拒绝写入，不能污染 collection；
- 返回 NaN/Inf：拒绝写入；
- Chroma collection 维度不匹配：失败并提示使用新的 collection 版本；
- API key 不写入事件和异常文本。

## 5. Collection 版本

5E 默认使用 `rentalmindpy_profile_v2` 和 `rentalmindpy_episodic_v2`。collection 名称本身属于配置契约；向量维度或模型发生不兼容变化时创建新版本，不在 Runtime 中迁移旧数据。
