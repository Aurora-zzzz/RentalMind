# 阶段 8C 开发说明：RAG、公开证据、纠纷摘要与业务状态

## 1. 这一阶段解决什么问题

阶段 8B 已能处理核心租房决策和合同辅助。阶段 8C 补齐旧 RentalMind 中尚未迁移的外围能力：通用租房知识检索、指定房源公开证据核验、租赁纠纷事实摘要，以及跨会话房源决策恢复。

仍然只有一个 Runtime：

```text
模型选择 Tool
  -> Registry / Schema / Policy
  -> 知识 Retriever 或确定性 Workflow
  -> canonical Tool Result message
  -> Runtime 决定继续、回答或降级
```

## 2. RAG 与四层 Memory 的区别

RAG 使用独立的 `rentalmindpy_knowledge_v1` collection，保存项目维护的租房领域文档；Memory 的 Profile/Episodic collection 保存用户和历史事件。两个系统可共用现有 `rentalmind-chromadb` 容器和 BGE Embedding，但不能混用数据或查询边界。

RAG 是按需能力。普通推荐不会自动检索；合同审查返回 `knowledge_queries` 后，模型可以选择调用知识 Tool。Runtime 仍是唯一执行控制中心。

## 3. 主要文件

- `src/rentalmind/knowledge/`：知识文档、分块、Embedding、Store 和 Retriever；
- `data/knowledge/rental/`：演示知识文档；
- `scripts/ingest_rental_knowledge.py`：离线导入 Chroma；
- `src/rentalmind/capabilities/knowledge.py`：`search_rental_knowledge`；
- `src/rentalmind/domain/rental/verification.py`：证据关联 Workflow；
- `src/rentalmind/capabilities/evidence.py`：公开搜索和核验报告 Tool；
- `src/rentalmind/domain/rental/dispute.py`：纠纷事实摘要；
- `src/rentalmind/capabilities/dispute.py`：纠纷摘要 Tool；
- `src/rentalmind/domain/rental/redis_decision.py`：当前案件决策 Redis Store。

## 4. 运行边界

- `memory_mode=none` 使用带演示语料的确定性内存知识库，测试不需要 Docker；
- `memory_mode=remote` 使用现有 Redis/Chroma 容器，知识 collection 与 Memory collection 分离；
- 未配置公开搜索 Provider 时，`search_public_evidence` 显式返回 `provider_unavailable`，不会伪造网页证据；
- 公开证据不是产权、真实性或法律结论；
- 纠纷摘要不创建真实工单；
- 知识检索结果默认不写入长期 Memory。

## 5. 验收

```powershell
$env:PYTHONPATH='.;src'
python -m pytest -q
```

必须覆盖：知识分块和引用、无命中、Chroma 失败、合同后按需 RAG、同名小区不归因、公开搜索失败、纠纷证据缺口、Redis 决策状态和旧阶段测试回归。

## 6. Docker 运行与知识导入

容器运行复用已经存在的 `rentalmind-redis` 和 `rentalmind-chromadb`，不启动新的
Redis/Chroma。`docker-compose.yml` 加入外部网络 `rentalmind_rentalmind-network`，
因此容器内的 `redis` 和 `chromadb` 服务名会解析到 RentalMind 网络中的两个基础设施
容器，而不是 EchoMind 网络中的同名服务。

```powershell
cd D:\LLM\RentalMindAgentPy
docker compose --env-file .env.docker.example config --quiet
docker compose --env-file .env.docker.example run --rm rentalmind-agent-py
docker compose --env-file .env.docker.example run --rm rentalmind-agent-py scripts/ingest_rental_knowledge.py
```

第二条命令验证 Python、BGE 模型挂载以及基础运行时；第三条命令把演示 Markdown
文档写入独立的 `rentalmindpy_knowledge_v1` collection。不要使用 `docker compose down -v`，
以免删除 RentalMind 的 Redis/Chroma 数据卷。
