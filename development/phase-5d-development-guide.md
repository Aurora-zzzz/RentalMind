# 阶段 5D 开发说明：复用现有 Redis/Chroma 完成真实集成

## 1. 这一阶段要解决什么问题

5A、5B、5C 已经把 Memory 的模型、读取、写入和 Runtime 边界写成了 Python 代码，但之前主要依赖单元测试和内存中的假对象。5D 要回答一个更实际的问题：

> 这套四层 Memory 能不能在不破坏旧项目数据的前提下，真正写入并读回现有 Docker 服务？

本阶段只验证基础设施接线和边界，不实现房源、搜索、推荐等业务。

## 2. 复用哪些容器

复用已经运行的两个 RentalMind 容器：

| 逻辑层 | 容器 | 宿主机访问 | 用途 |
|---|---|---|---|
| Working/Summary | `rentalmind-redis` | `127.0.0.1:16379` | 会话近期消息和摘要 |
| Profile/Episodic | `rentalmind-chromadb` | `127.0.0.1:18001` | 用户画像和历史事件 |

本阶段不会重启、升级、清空或迁移这些容器，也不会使用 EchoMind 的 Redis/Chroma 数据。

如果以后把 Python Runtime 放入同一个 Docker 网络，连接地址应改成容器服务名：`redis:6379` 和 `chromadb:8000`。当前集成脚本在宿主机执行，因此会把 `.env` 中的 Docker 内部地址转换成已映射端口。

## 3. 代码改动如何串起来

### 3.1 `src/rentalmind/memory/config.py`

这里是所有 Memory 连接配置的唯一入口。5D 新增三个隔离配置：

- `MEMORY_NAMESPACE`：Redis key 的前缀；
- `CHROMA_PROFILE_COLLECTION`：画像 collection 名；
- `CHROMA_EPISODIC_COLLECTION`：情景记忆 collection 名。

这样可以让新项目的 key 变成类似 `rentalmindpy:working:用户:会话`，而不是误用旧项目的 `memory:*` key。

### 3.2 `src/rentalmind/memory/backends/redis_stores.py`

Working 和 Summary 仍然只通过各自的 Store 操作 Redis。Store 会自动加 namespace，调用方不需要自己拼 key。

Summary 和 Profile 写入还增加了简单的版本保护：旧版本不能覆盖新版本。这不是完整的分布式事务，但能防止普通的乱序写入覆盖较新的摘要或画像。

### 3.3 `src/rentalmind/memory/backends/chroma_stores.py`

测试时可以继续注入假的 collection。真实远程运行时，5D 使用 Chroma 0.5.x 的 `/api/v1` HTTP 接口：

1. 取得或创建指定 collection；
2. 用 `upsert` 保存画像或事件；
3. 用 `get` 做精确 ID/metadata 过滤；
4. 用 `query` 完成受用户边界约束的有限查询；
5. 把 HTTP 错误转换为 Memory 层异常，让 Runtime 记录失败而不是崩溃。

5D 的初始验收使用一维中性向量，只是为了让远程服务能够持久化记录而不强制宿主机安装 ONNX/HNSW 本地模型。阶段 5E 已在不改变 `MemoryQueryPlan` 或 Runtime 边界的前提下，引入独立的 `EmbeddingProvider` 和 v2 collection；5D 文档中的一维向量描述属于历史阶段边界。

### 3.4 `scripts/check_memory_integration.py`

这是 5D 的一键黑盒验收脚本。它的逻辑顺序是：

```text
读取 .env
  -> 转换为宿主机端口
  -> 强制一次性 namespace/collection
  -> Working 写入/读取
  -> Summary 写入/读取
  -> Profile 写入/读取
  -> Episodic 写入/读取
  -> 真实 Runtime 执行一次请求
  -> 检查 Runtime 结束后的 Profile 写入
  -> 删除本次唯一测试记录
```

脚本使用随机后缀生成用户、会话和事件 ID，因此不会碰到已有业务记录。`finally` 块负责清理 Redis key 和 Chroma 文档。

执行命令：

```powershell
cd D:\LLM\RentalMindAgentPy
python -m pip install -e ".[memory]"
python scripts/check_memory_integration.py
```

成功时会输出 `stage 5D memory integration: PASS`。如果服务未运行、端口不通或协议失败，脚本会返回错误；它不会自动启动或修改 Docker。

## 4. 为什么没有直接用本地 `chromadb.HttpClient`

现有服务是 Chroma 0.5.23，而当前较新的 Python client 使用了不兼容的 API 版本；同时本地 client 还可能加载 ONNX/HNSW 二进制。5D 的目标是验证“现有容器能否被项目安全复用”，所以远程模式直接使用服务的稳定 HTTP 协议，避免把本地模型运行时带进 Runtime。

这是一项明确的阶段边界：5D 验证连接、隔离、持久化、过滤和 Runtime 生命周期；真实向量 Embedding 和语义排序由阶段 5E 的 `check_memory_semantic.py` 验证。

## 5. 测试分层

- `python -m pytest -q`：默认只运行不依赖 Docker 的单元/契约测试；
- `python scripts/check_memory_integration.py`：主动连接现有容器，执行真实读写验收；
- `RENTALMIND_RUN_INTEGRATION=1 python -m pytest -q -m integration`：如果需要把真实验收纳入 pytest，可执行显式标记的集成测试。

这三种测试分别回答：代码逻辑正确吗、服务真的接得上吗、集成验收能否被测试框架重复执行。

宿主机远程模式只需要安装 `.[memory]`（Redis 客户端）。如果未来选择 Chroma 本地持久化模式，再额外安装 `.[memory-local]`；这会引入本地 Chroma 的 ONNX/HNSW 依赖，不是 5D 复用现有容器所必需的。

## 6. 这一阶段完成后的边界

完成 5D 后，逻辑闭环是：

```text
Runtime
  -> MemoryReader 读取四层记忆
  -> ContextProvider 提供给模型
  -> Runtime 完成主循环
  -> MemoryWriter 写入四层记忆
  -> Redis/Chroma 持久化
```

仍然没有加入：真实租赁业务、RAG、MCP、长期记忆清理任务、流式响应、多 Agent、第二个 Agent Loop 或新的状态来源。
