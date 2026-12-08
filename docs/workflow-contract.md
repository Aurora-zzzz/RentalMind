# Adaptive Workflow Contract

**状态：已实现第一版租房自适应 Workflow。**

## 1. 目的

Workflow 是领域约束和结果解释器，不是第二个 Agent。它接收一次已经执行完成的能力结果，计算下一步允许的选择，并把选择交回 Runtime/主模型。

```text
Tool Result
  -> Workflow.observe()
  -> WorkflowEvaluation
  -> 主模型选择
  -> Runtime 校验并执行
```

Workflow 不得直接调用 Tool、LLM、Memory、数据库或 Event Log，也不得创建自己的 `while` 循环。

## 2. Adaptive 的含义

Workflow 固定的是边界，而不是完整顺序：

- 允许的能力集合；
- 可修改的字段；
- 硬约束和软偏好的边界；
- 最大调整次数和搜索轮次；
- 用户必须确认的变化；
- 完成和失败条件。

Workflow 不固定下一步一定是什么。模型可以根据结构化结果选择再次搜索、放宽安全的软条件、比较候选、询问用户或结束。

## 3. 核心接口

`AdaptiveWorkflow` 提供三个边界：

- `observe(task, observation)`：把一次 Tool 结果投影为新的 TaskState 和有限的 `WorkflowEvaluation`；
- `evaluate(context)`：只产生 `AdaptationOption`，不执行能力；
- `apply_patch(task, patch)`：验证并应用模型选择的约束变化。

`ConstraintPatch` 只能修改 Workflow 声明的字段。未知字段、硬约束变化、超出调整预算或不在当前选项中的 Patch 都会被拒绝。

## 4. 租房 Workflow

当前实现为 `rental_hunt`：

- 无候选时，可以提出扩大区域、放宽地铁偏好或降低面积下限；
- 明确的最高预算、城市、户型和租赁类型不能被静默修改；
- 超过搜索轮次或调整次数时必须询问用户或结束；
- 有候选时不强制执行比较、风险检查或看房清单，模型可按目标选择。

第一版不在 Workflow 内调用 LLM。主 Runtime 的模型回合负责选择，Workflow 只负责领域边界和结果解释。
