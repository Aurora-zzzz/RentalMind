# 阶段 6 开发说明：第一个真实租房业务闭环

## 1. 这一阶段解决什么问题

阶段 1 到阶段 5E 已经建立了 Runtime、Registry、Context、DeepSeek Adapter 和四层 Memory，但项目还没有真正的租房业务能力。

阶段 6 只选择一个最小切片：**搜索房源**。

它不把旧 RentalMind 的所有代码搬过来，而是提取必要的业务语义，用新的契约重新接入：

```text
用户消息
  -> Runtime
  -> 模型选择搜索 Tool
  -> Registry 校验能力和参数
  -> 房源搜索服务
  -> Tool Result message
  -> 模型生成最终回答
  -> Memory 写入
```

## 2. 为什么先做一个 Tool

如果一开始就实现多个 Workflow、Planner 和外部数据源，出现问题时无法判断是 Runtime、业务规则、模型还是数据连接导致的。

先实现一个只读 Tool，可以验证最关键的闭环：

1. 能力能否被 Registry 发现；
2. 模型能否选择它；
3. 参数能否被统一校验；
4. 结果能否进入下一轮模型；
5. 模型能否基于结果回答；
6. Run 结束后 Memory 能否继续写入。

## 3. 文件如何分工

### `src/rentalmind/domain/rental/models.py`

定义房源和搜索请求的数据结构。这里不依赖 Redis、Chroma、LLM 或 Runtime。

### `src/rentalmind/domain/rental/repository.py`

定义房源数据访问接口。它只说明“如何搜索”，不决定数据来自哪里。

### `src/rentalmind/domain/rental/in_memory.py`

读取演示 JSON，并按搜索条件过滤。后续可以替换为数据库实现。

### `src/rentalmind/domain/rental/search.py`

负责确定性过滤和排序。相同输入必须得到相同顺序的结果。

### `src/rentalmind/capabilities/rental.py`

把领域服务包装成 Runtime 能识别的 `ToolSpec`，包含名称、Schema、输出和副作用声明。

### `src/rentalmind/app/bootstrap.py`

是唯一的应用装配入口。它负责把 LLM、Registry、业务 Tool 和可选 Memory 连接起来，不负责业务执行。

### `scripts/run_rental_demo.py`

提供 Fake 和 DeepSeek 两种模式。Fake 模式用于确定性验收，DeepSeek 模式用于手工演示。

## 4. Fake 模式的执行过程

运行：

```powershell
python scripts/run_rental_demo.py --mode fake
```

Fake LLM 第一轮提出：

```text
search_rental_listings
```

Runtime 执行 Tool 后，第二轮 Fake LLM 读取 Tool Result 并输出最终回答。

Fake LLM 不是业务逻辑，它只是用来稳定验证 Runtime 的消息和事件链条。

## 5. Docker 模式

已有 EchoMind 镜像继续复用，不创建新 Python 环境：

```powershell
docker compose --env-file .env.docker.example run --rm rentalmind-agent-py `
  scripts/run_rental_demo.py --mode fake
```

容器中的模型路径是 `/app/models/bge-base-zh-v1.5`。模型来自宿主机挂载，不复制进新镜像。

如果启用真实 Memory：

```powershell
docker compose --env-file .env.docker.example run --rm rentalmind-agent-py `
  scripts/run_rental_demo.py --mode fake --memory remote --show-events
```

真实 DeepSeek 演示需要明确执行：

```powershell
docker compose --env-file .env.docker.example run --rm rentalmind-agent-py `
  scripts/run_rental_demo.py --mode deepseek --memory remote
```

## 6. 本阶段不做什么

- 不迁移旧 Planner；
- 不迁移旧意图缓存；
- 不把菜单写死到 Context；
- 不实现数据库；
- 不实现 RAG 或 MCP；
- 不实现 Plan Compiler；
- 不实现 Workflow Agent Loop；
- 不加入 urgency；
- 不创建第二套 Runtime。

## 7. 完成标准

阶段 6 完成后，以下测试必须通过：

- 房源过滤和排序是确定性的；
- Registry 能发现 `search_rental_listings`；
- Runtime 能执行该 Tool；
- 非法参数不会进入领域服务；
- Tool Result 进入下一轮 canonical messages；
- 模型根据 Tool Result 生成最终回答；
- Event Log 记录完整调用链；
- 默认单目标请求不调用独立理解 LLM；
- Memory 失败不会覆盖业务回答；
- Docker 复用镜像能够加载 BGE 模型。
