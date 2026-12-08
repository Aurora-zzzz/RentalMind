# Rental Knowledge RAG Contract

**状态：阶段 8C 已接入独立的租房领域知识检索 Tool。**

## 1. Knowledge 与 Memory 的边界

知识库回答通用租房问题；四层 Memory 保存用户、会话和历史决策。二者可以复用同一个 Chroma 服务，但必须使用不同 collection：

```text
rentalmindpy_profile_v2
rentalmindpy_episodic_v2
rentalmindpy_knowledge_v1
```

知识库文档由离线导入脚本维护，Runtime 只读检索，默认不会把知识库内容写入用户画像或情景记忆。

## 2. 文档与分块

`KnowledgeDocument` 至少包含 `doc_id`、`title`、`content`、`source`、`version`、`domain`。导入器以稳定的 `doc_id` 和 `chunk_id` 幂等写入，分块内容必须保留来源、版本和有效日期元数据。

当前演示语料位于 `data/knowledge/rental/`，内容是经过项目维护的通用租房说明，不代表特定地区的正式法律意见。

## 3. 检索流程

```text
模型选择 search_rental_knowledge
  -> Registry / Schema / Policy
  -> EmbeddingProvider
  -> rentalmindpy_knowledge_v1
  -> 带 score、source、citation 的 Tool Result message
  -> 下一轮模型回答
```

`search_rental_knowledge` 是按需 Tool。普通推荐、比较和风险筛查不会自动触发 RAG。合同审查可以返回 `knowledge_queries`，但是否检索仍由模型提出调用，Runtime 负责校验和执行。

## 4. 结果与失败

结果必须明确：

- `knowledge_status=matched` 或 `no_match`；
- 每个片段的 `chunk_id`、来源和引用标识；
- 知识库版本；
- 没有访问公开网页；
- 不构成法律结论。

Embedding、Chroma 或 collection 失败时，Tool 结果应作为结构化错误返回；不能补造知识，也不能覆盖已经完成的确定性业务结果。

## 5. 禁止事项

- 不从 Profile/Episodic collection 查询通用租赁规则；
- 不把用户提供的合同事实写入知识库；
- 不在知识 Tool 内创建 Agent Loop；
- 不把检索片段当成实时政策、产权证明或法律意见；
- 不让 Workflow 直接绕过 Registry 访问 Chroma。
