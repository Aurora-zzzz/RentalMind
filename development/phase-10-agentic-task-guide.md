# 阶段 10 开发说明：Adaptive Workflow 与 Agentic Task

## 1. 这一阶段解决什么问题

之前 Runtime 已经可以让模型选择 Tool，但模型每次只看到当前结果，没有一个长期目标对象来保存“已经试过什么、为什么调整、用户后来改变了什么”。

本阶段增加两个互补组件：

- Adaptive Workflow：规定领域边界，并根据一次结果给出有限的下一步选项；
- Agentic Task：保存跨 Run 的长期目标和进度。

它们都不拥有 Agent Loop。真正的循环仍然只有 `Runtime.run()`。

## 2. 一次租房任务是如何运行的

```text
用户提出“帮我找房”
  -> Runtime 创建 rental_hunt Task
  -> 模型选择 search_rental_listings
  -> Workflow 观察结果
  -> 如果没有结果，生成合法调整选项
  -> 模型选择扩大区域或询问用户
  -> Runtime 校验 Patch
  -> 再次调用 Tool
  -> 推荐/比较/风险检查由模型按需选择
  -> 形成方案或等待反馈
```

“自适应”不是 Workflow 写死了所有步骤，而是它明确了哪些变化安全，模型在这些边界内选择实际路径。

## 3. 文件职责

### 通用任务和 Workflow

- `src/rentalmind/tasks/models.py`：TaskState、TaskLimits 和状态序列化；
- `src/rentalmind/tasks/store.py`：内存和 Redis TaskStore；
- `src/rentalmind/tasks/registry.py`：任务类型和 Workflow 的注册；
- `src/rentalmind/workflows/models.py`：观察、选项和约束 Patch；
- `src/rentalmind/workflows/contracts.py`：不执行 I/O 的 Workflow 接口；
- `src/rentalmind/workflows/registry.py`：Workflow 注册表。

### 租房领域

- `domain/rental/workflows/rental_search.py`：搜索结果解释和安全调整策略；
- `domain/rental/tasks/rental_hunt.py`：把租房 Workflow 注册成 `rental_hunt` Task。

### Runtime 接入

- `runtime/actions.py`：增加 `update_task` 动作；
- `runtime/events.py`：增加任务事件；
- `runtime/reducer.py`：记录 Task 引用和任务状态投影；
- `runtime/loop.py`：统一处理创建、观察、调整、等待和完成；
- `runtime/persistence/codec.py`：保存 Run 的 `task_id` 引用；
- `context/providers/task.py`：把只读任务状态和合法选项提供给模型。

### HTTP

- `api/schemas.py`：增加 `task_id` 和任务响应；
- `api/main.py`：支持用 `task_id` 继续任务和查询任务；
- `api/lifecycle.py`：把 Redis TaskStore 接入现有 Runtime。

## 4. 为什么没有单独的 Task Loop

如果 Task 自己执行 Tool、自己维护消息、自己重试，就会出现两个状态中心：Runtime 不知道 Task 做了什么，Event Log 也无法完整记录。当前设计让 Task 只返回建议，所有实际动作仍回到 Runtime，因此可以复用现有预算、权限、错误和持久化机制。

## 5. 验收方式

- 普通聊天不会自动创建 Task；
- 明确的租房长期目标会创建 `rental_hunt`；
- 空搜索结果会生成受限的扩大区域选项；
- 模型可以选择选项并再次搜索；
- 修改明确预算会被拒绝；
- `task_id` 可以在新的 Run 中接收用户反馈；
- TaskState 写入 Redis 后，重建 Runtime 仍可恢复；
- 所有旧 Runtime、Tool、Memory 和 HTTP 测试继续通过。
