# Planning Contract

**状态：阶段 8C 已实现领域请求理解、受约束 Plan Compiler 和租房业务能力映射**

## 1. 目的

Planning 解决的是“用户一次提出多个目标或明确顺序时，如何把目标组织成可验证的步骤”。它不替代 Runtime，也不把每个业务场景写成死流程。

```text
用户输入
  -> Complexity Gate
  -> Domain Request Understanding（最多一次）
  -> Plan Compiler（仅真正需要多步骤时）
  -> Plan Validator
  -> Runtime 接受 PlanCreated
  -> Context Provider 给模型建议
  -> Runtime 仍决定 Tool、预算和终止
```

普通单目标请求不创建 Plan。

## 2. Intent 与 Plan 的边界

`IntentSet` 描述用户目标、实体、缺失信息和目标之间的关系；它不选择 Tool。

`Plan` 描述为了完成这些目标需要关注的步骤；它只保存候选能力名称、依赖和验收条件，不保存 Tool 实例，不执行 I/O。

领域意图类型目前包括：

- `search_listings`
- `compare_listings`
- `recommend_listings`
- `listing_risk`
- `viewing_checklist`
- `contract_review`
- `knowledge_query`
- `listing_verification`
- `dispute_summary`
- `viewing_request`
- `user_goal`

这些是领域事实，不等于同名 Tool。当前 `search_listings` 可提出
`search_rental_listings`，`recommend_listings` 可提出
`recommend_rental_listings`，`compare_listings` 可提出
`compare_rental_listings`，`listing_risk`、`viewing_checklist` 和
`contract_review` 分别提出对应的风险、看房清单和合同审查能力；`knowledge_query`、
`listing_verification` 和 `dispute_summary` 分别提出知识检索、公开证据和纠纷摘要能力。
最终仍由模型提出调用、Runtime 校验并执行。

## 3. Plan Schema

```text
Plan
  plan_id
  version
  objective
  steps[]
  global_constraints[]
  completion_condition

PlanStep
  step_id
  objective
  input_requirements[]
  candidate_capabilities[]
  dependencies[]
  completion_condition
  status: pending | ready | running | completed | blocked | skipped
```

计划步骤只能引用注册表中存在的能力。依赖图必须无环；步骤 ID 必须唯一；一个计划最多有一个 `running` 步骤。

## 4. Compiler 与 Validator

`DeterministicPlanCompiler` 是阶段 7 的离线实现：

- 只有多意图、显式依赖或有序步骤才生成计划；
- 不调用 Tool；
- 不写 Event Log；
- 不维护消息历史；
- 不开启第二个 Agent Loop。

`PlanValidator` 在 Runtime 接受计划前检查：

1. 计划和步骤字段完整；
2. 步骤 ID 和依赖引用合法；
3. 依赖图无环；
4. 候选能力存在于 Capability Registry。

任何检查失败都会记录计划编译失败并结束当前 Run，不把非法计划当作事实。

## 5. Runtime 集成

Runtime 在理解完成后决定是否调用 Compiler，并通过 `PlanCreated` 写入 `RunState.plan`。计划通过 `PlanningProvider` 以 advisory system message 提供给主模型。

工具调用仍走既有管线：

```text
模型提出 ToolCall
  -> Registry
  -> 参数校验
  -> Policy
  -> ToolExecutor
  -> ToolResult message
```

Runtime 会根据成功、不可重试失败更新对应步骤状态并记录 `PlanUpdated`。这只是计划进度投影，不会让 Plan 自己调用下一个 Tool。主模型可以根据新结果继续调用、询问用户或生成最终回答。

模型可返回 `update_plan`，但只能提交完整、版本递增且通过 Validator 的计划；不能直接修改 RunState。

## 6. 非目标

阶段 7/8C 不实现：并行计划执行、Workflow DSL、真实生产房源数据源、真实公开搜索 Provider、后台任务调度或多 Agent。阶段 10 的 Adaptive Workflow 和 Agentic Task 不再依赖 Plan 作为第二个执行中心；任务调整仍通过 Runtime 的统一动作和事件管线完成。未来扩展仍必须保持 Runtime 是唯一执行控制中心。
