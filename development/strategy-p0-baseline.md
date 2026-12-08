# P0：策略质量基线（给开发初学者的说明）

## 这一阶段要解决什么问题

原来的评测主要回答“工具有没有被调用、事件有没有结束”。但 Agent 可能工具轨迹正确，最后仍然漏掉用户目标。因此 P0 先把“工程正确”和“用户任务质量”分成两张表，再固定之后所有策略实验的规则。

P0 不修改 Runtime，也不优化 Planning、Context、Memory、RAG 或租房领域规则。它只建立评测契约、实验清单、版本指纹和基线报告。

## 文件如何串起来

1. `data/eval/strategy_quality_rubric_v1.json`
   - 30 个场景各有一份“应该完成什么”的规格。
   - 里面写目标、子目标、硬约束、参考事实、禁止推断、必须/禁止工具和最终回答要求。
   - 它是评分器的输入，不是模型 Prompt。

2. `src/rentalmind/evaluation/quality_models.py`
   - 把上面的 JSON 转成 Python 数据模型。
   - `QualityDimensionResult` 表示一个维度的结果；不适用时是 `score=None`，不会偷偷算满分。

3. `src/rentalmind/evaluation/quality.py`
   - 根据场景规格和 Runtime 产物计算任务质量。
   - 它和旧 `assertions.py` 并列工作：旧断言看工程边界，新评分看任务是否完成。

4. `src/rentalmind/evaluation/models.py` / `runner.py`
   - 保留原有 ScenarioResult，同时从 ModelCallCompleted 和 ContextCompactionCompleted 事件投影每场 Token、Provider、Model 和 usage 状态。
   - 这样报告不需要再次猜测模型调用次数。

5. `src/rentalmind/evaluation/provenance.py`
   - 记录 Git、场景目录、Rubric 和实验配置的 SHA-256。
   - 当前场景实际由旧 16 个场景和新增 14 个场景合并而成，因此报告使用复合目录指纹。

6. `data/eval/strategy_experiment_matrix_v1.json`
   - 固定 P1-P6 的假设、对照组、唯一变化因素、指标、重复次数和什么时候才允许改策略。
   - 看到结果后不能临时换指标。

7. `data/eval/strategy_holdout_v1.json`
   - 10 个冻结保留案例，用于之后验收和最终复验。
   - P1-P6 调参时不能根据它们的结果改规则。

8. `scripts/audit_strategy_quality.py`
   - 在运行模型前检查：30 个场景是否都有规格、矩阵是否包含 6 类实验、保留集是否有版本和哈希。

9. `scripts/run_strategy_baseline.py`
   - 复用现有 RuntimeScenarioRunner 和 DeepSeek Adapter。
   - `--provider fake` 是离线工程回归；`--provider deepseek` 才是实际模型证据。
   - 输出 JSON 和 Markdown，包含每场回答、工具轨迹、事件类型、质量维度、Token、延迟和 provenance。

11. `scripts/run_strategy_holdout.py`
    - 只运行冻结的 H01-H10 before 集，不把它们用于调参。
    - H05 使用专用两轮偏好更正 Runner，并在第二轮后回读 Profile；它不使用普通单轮流程冒充 Memory 证据。

10. `tests/evaluation/test_quality_contract.py` 和 `test_strategy_provenance.py`
    - 防止 Rubric 少场景、保留集与已分析场景重叠、N/A 被算成 1.0、工具正确但最终回答为空仍被判通过，以及目录指纹缺失。

## 执行顺序

先审计契约，再跑离线 Fake，最后在 Key、网络和超时都可用时跑一次真实 DeepSeek。真实结果生成后只做分类和记录；P0 不根据一次结果直接改业务策略。

## 已知限制

- v1 的自然语言评分主要是确定性规则和回答要求，不是校准后的人工或 LLM 评审。
- S08/S09 的原始输入有前置条件问题，策略实验需要独立修正版；历史场景不能被覆盖。
- S15 是专用跨会话生命周期场景，不能用普通单轮 Runner 证明真实模型的 Memory 生命周期质量。
- 没有 Provider 价格配置时成本只能标记 `not_configured`。
- 保留集虽已冻结并有哈希，含专用生命周期流程的案例必须在专用 Runner 适配后才可作为完整真实模型保留集证据。

## P0 完成后的状态

P0 的输出是“可复核的测量基线”，不是“所有策略已经优化”。初始计划要求 P0 后等待确认；在用户明确要求连续执行后，P1-P8 按依赖顺序继续完成。

## 本次实际结果

- 离线工程回归：30/30，完整回归 `175 passed, 3 skipped`。
- 真实 DeepSeek 当前策略基线：30 个场景中 16 个任务质量通过；`final_answer_usefulness` 平均 0.5667，`evidence_support` 平均 0.9231。
- 真实模型总调用 82 次，输入 87,861 tokens，输出 32,623 tokens；价格未配置，所以成本状态是 `not_configured`。
- 失败分类为 14 个任务质量问题、2 个工程契约问题。常见问题是最终回答没有明确覆盖某个要求；这正是旧工程通过率不能说明任务质量的证据。
- 冻结保留集 before 基线执行了 10/10；其中 H05 使用进程内四层 Memory 注入并完成 Profile 回读。H05 结果未通过：模型回答正确，但 Profile 实际写入为 `avoid:求电梯`，没有形成期望的 `prefer:电梯房` 与 `avoid:顶楼`，这暴露出记忆候选提取/更正策略问题。该结果只作为基线证据，不在 P0 修改业务策略。
