# P1：Planning 三臂真实模型实验（给开发初学者的说明）

## 这一阶段要回答什么

P0 只规定了“怎么测”。P1 只改变一个因素：是否进入可选的请求理解和计划预处理，比较三种策略：

1. `complexity_gate`：当前默认策略，只有复杂度门判断需要时才理解和编计划。
2. `always_understand`：每个请求都进入一次有界理解/计划预处理。
3. `direct_no_plan`：每个请求都直接进入主 Runtime 模型循环，不做理解/计划预处理。

三臂共用 DeepSeek Provider、工具注册表、房源 fixture、Runtime 主循环、提示词、运行上限、场景和质量 Rubric。没有复制一套 Runtime，也没有修改租房业务规则。

## 文件如何串起来

1. `src/rentalmind/evaluation/planning_strategies.py`
   - 提供两个只用于评测的复杂度分类器。
   - `apply_planning_arm()` 只替换 Runtime 已有的注入点；默认 `complexity_gate` 不做任何替换。
   - 它不执行模型、不调用工具、不维护第二个循环。

2. `scripts/run_planning_strategy_experiment.py`
   - 读取冻结的场景目录和 P0 Rubric。
   - 对同一组场景按三臂、三次重复顺序运行现有 `RuntimeScenarioRunner`。
   - 从 EventLog 统计理解和计划事件，从 `ModelCallCompleted` 投影 Token/Provider/Model，从结果计算任务质量。
   - 每条结果保留 strategy arm、repetition、run_id、回答、工具轨迹、事件、质量分数、失败和 provenance。

3. `tests/evaluation/test_planning_strategies.py`
   - 验证默认门控不被替换。
   - 验证 always 臂确实进入理解预处理。
   - 验证 direct 臂对复杂请求确实跳过理解和计划。

4. `data/eval/strategy/p1_planning_deepseek.json/.md`
   - 是真实 DeepSeek 的完整实验结果，不与 Fake 报告混合。
   - `p1_deepseek_smoke_escalated.json/.md` 是 API 链路 smoke，只用于确认真实 Provider 可用，不作为结论样本。

## 实际实验口径

- 场景：9 个 P1 调参场景，覆盖简单单目标、独立多意图、依赖多意图、显式顺序、缺失信息、歧义和安全边界。
- 重复：每臂 3 次，共 81 条运行；没有使用 P0 冻结保留集。
- 真实模型：`deepseek-v4-flash-0731`。
- 成本：Provider 价格未配置，报告中的 `cost_status` 为 `not_configured`，不能解读为免费。
- 质量：使用 P0 冻结的确定性 Rubric；没有未经校准的 LLM-as-Judge。

## 结果与解释边界

当前实验报告记录：

| arm | 任务质量通过 | 平均质量分 | 输入 Token | 平均延迟 |
| --- | ---: | ---: | ---: | ---: |
| `complexity_gate` | 15/27 | 0.9204 | 90,971 | 16,900.355 ms |
| `always_understand` | 13/27 | 0.9018 | 116,668 | 15,367.490 ms |
| `direct_no_plan` | 17/27 | 0.9043 | 52,588 | 12,677.107 ms |

相对当前门控的配对结果：

- `always_understand` 平均质量分低 0.0185，输入 Token 多 25,697；
- `direct_no_plan` 平均质量分低 0.0160，输入 Token 少 38,383，延迟更低，但子目标覆盖和工具选择各出现一次缺失/退化，且有一个合同+知识请求因参数修复耗尽而终止；
- 81 条中只有这一条运行错误，错误被保留在报告中，没有删除或改评分口径。

因此 P1 的策略决策是：保留 `complexity_gate`，不解锁 Planning 业务策略修改。这个结论只适用于当前 9 个调参场景和当前模型配置；它不是“复杂度门在所有任务上都最优”的普遍证明。

## 验收结论

- 三臂均使用真实 DeepSeek，Provider smoke 成功。
- 三臂样本完整配对：9 场景 × 3 重复均有三臂记录。
- Token、延迟、事件链、工具轨迹和 provenance 均已记录。
- 发现的单个模型/工具失败作为有效失败样本保留。
- 没有修改 Runtime 主循环、Understanding 规则、Plan Compiler 或领域业务策略。
- P1 已完成，下一阶段 P2 可以在不使用 holdout 的前提下比较 Context 策略。
