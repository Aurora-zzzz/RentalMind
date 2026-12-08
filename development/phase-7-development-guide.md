# 阶段 7 开发说明：领域请求理解与受约束计划

这一步的目标不是把租房业务写成固定流程，而是让 Runtime 能看懂“一个请求里有几个目标、目标是否有顺序”，并把这个信息变成模型可以参考、Runtime 可以审计的 Plan。

## 1. 这一阶段解决什么问题

例如：

```text
先找上海浦东的两室房源，然后推荐适合我的房子
```

这不是一次孤立的 Tool 调用，而是两个有关联的目标。阶段 7 会：

1. 把请求拆成 `search_listings` 和 `recommend_listings`；
2. 记录它们的依赖关系；
3. 编译成两个 Plan Step；
4. 把计划交给主模型参考；
5. 由 Runtime 继续控制 Tool 调用和最终回答。

普通的“帮我找上海房源”仍然跳过独立理解和 Plan。

## 2. 新增文件

### `src/rentalmind/understanding/domain_intents.py`

保存租房领域的意图名称。它只描述用户目标，不绑定某个 Tool。

### `src/rentalmind/understanding/domain_understanding.py`

一个确定性的、最多调用一次的领域理解器。它负责：

- 按连接词拆分目标；
- 判断搜索、比较、推荐、看房等意图；
- 提取城市、区域、预算、户型等实体；
- 产生 `IntentSet` 和目标关系。

它不能调用 Tool、修改 RunState 或写 Event Log。

### `src/rentalmind/planning/models.py`

定义 `Plan`、`PlanStep` 和步骤状态。模型是不可变的，修改必须生成新版本。

### `src/rentalmind/planning/compiler.py`

定义 `PlanCompiler` 接口和确定性实现。只有多目标请求才会生成计划。

### `src/rentalmind/planning/validator.py`

检查依赖图、版本和能力引用，防止 Runtime 接受无法执行或自相矛盾的计划。

### `src/rentalmind/context/providers/planning.py`

把已接受的计划转换为 advisory 上下文，不做执行。

### `docs/planning-contract.md`

记录本阶段的 Schema、边界和 Runtime 集成契约。

## 3. 修改文件

- `runtime/state.py`：增加 `plan` 和 `current_step_id`，但仍由 Runtime/Reducer 唯一维护。
- `runtime/events.py`：增加计划编译、创建和更新事件。
- `runtime/reducer.py`：通过事件把计划投影进 RunState。
- `runtime/actions.py`：支持受校验的 `update_plan` 动作。
- `runtime/loop.py`：在理解完成后按需编译计划，并在工具结果后更新步骤状态。
- `context/assembler.py`：加入 Planning Provider。
- `app/bootstrap.py`：把领域理解器和 Compiler 接入统一应用组装入口。
- `README.md`、`docs/architecture.md`、`docs/event-model.md`、`docs/runtime-contract.md`：同步当前阶段状态。

## 4. 一次请求的完整链路

```text
用户消息
  -> ComplexityClassifier
  -> RentalDomainRequestUnderstanding
  -> IntentSet
  -> DeterministicPlanCompiler（必要时）
  -> PlanValidator
  -> PlanCreated
  -> PlanningProvider
  -> 主模型决定是否调用 Tool
  -> Runtime 统一执行 Tool
  -> PlanUpdated
  -> 主模型继续或给最终回答
```

计划不会自己执行第二个 Tool，也不会绕过 Registry。这样既有多意图能力，又保留模型的自主选择和 Runtime 的安全控制。

## 5. 如何验证

运行：

```powershell
python -m pytest -q
```

重点查看：

- 单目标请求不会产生 `PlanCreated`；
- 多目标请求产生一个合法计划；
- 循环依赖和未知能力会被拒绝；
- Tool 成功后对应步骤变为 `completed`；
- 主模型上下文中出现 `planning` Provider；
- 既有阶段 1～6 测试仍然通过。

## 6. 本阶段没有做什么

没有接入数据库、生产房源、并行执行、Workflow DSL 或第二个 Agent。下一阶段如果要增加更多租赁能力，应先注册新的 Tool，再让领域意图和 Compiler 声明候选能力，不能在 Compiler 中直接调用业务函数。
