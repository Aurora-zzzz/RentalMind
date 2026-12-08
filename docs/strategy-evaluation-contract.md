# Strategy Evaluation Contract v1

本文件冻结 P0 的“策略质量评测”口径。它只增加评测层，不改变 Runtime、Planning、Context、Memory、RAG 或 Domain 的业务策略。

## 1. 两层结果必须分开

### Engineering correctness

这层回答“运行链路是否遵守工程契约”：工具参数和 Schema、必需/可选/禁止工具、调用顺序、EventLog/状态一致性、故障注入、预算和终止边界。现有 `ScenarioResult.scores` 与 `checks` 仍保留，用于这层。

### Agent task quality

这层回答“是否真正解决用户任务”：

`goal_understanding`、`subgoal_coverage`、`constraint_adherence`、`tool_selection_quality`、`evidence_support`、`uncertainty_handling`、`final_answer_usefulness`、`memory_use_quality`、`recommendation_quality`、`unnecessary_call_cost`。

每个维度都输出 `score`、`applicable`、`evidence`、`failure_reason`、`scorer_type` 和 `rubric_version`。不适用维度输出 `score=null`、`applicable=false`，不进入平均值，也不能默认算 1.0。工程检查通过不会自动转换成任务质量优秀。

当前 v1 主要使用确定性结构化规则和冻结回答要求；没有未经校准的 LLM-as-Judge gate。它是可审计的第一版质量代理，不宣称已经等同于人工语义评估。

### 语义回答评测（advisory）

确定性质量规则之外，已保存的真实 DeepSeek 回答可以通过
`scripts/judge_strategy_answers.py` 交给独立的 DeepSeek Judge 进行语义评估。
Judge 读取场景目标、硬约束、参考事实、实际工具结果和最终回答，输出 0～4 分的
目标理解、完整性、证据支撑、约束遵循、不确定性安全、可执行性和最终回答有效性。

该分数是 advisory：工程契约仍由确定性检查负责，未校准的 LLM Judge 不能单独
证明事实正确率，也不能替代人工复核。Judge 的规范位于
`data/eval/strategy/judge_rubric_v1.json`，结果位于
`data/eval/strategy/p0_deepseek_llm_judge.json`。

## 2. 场景质量规格

`data/eval/strategy_quality_rubric_v1.json` 覆盖当前 30 个场景。每个场景声明用户目标、子目标、硬约束、参考事实、禁止推断、适用维度、必需/禁止工具、最终回答要求、来源和实验 split。S08/S09 的原始输入前置条件问题和 S15 的专用 Memory 生命周期限制均保留在 `notes` 中，没有覆盖历史场景。

`S15_memory_lifecycle` 的质量结果必须来自专用生命周期 Runner；普通 `RuntimeScenarioRunner` 的单 Run 结果不能证明跨会话 Memory 任务质量。S08 的同名证据归因和 S09 的部分结果保留在策略实验中需要使用修正版输入。

## 3. 实验矩阵和保留集

`data/eval/strategy_experiment_matrix_v1.json` 冻结 P1 Planning、P2 Context、P3 Memory、P4 RAG、P5 Domain、P6 Failure 六类实验的假设、A/B/C arm、唯一变化因素、固定条件、指标、重复次数和进入策略修改的门槛。

`data/eval/strategy_holdout_v1.json` 是在策略调参前冻结的 10 个保留案例，具有独立版本和 SHA-256。P1-P6 不得依据其输出调参，只能在阶段验收和 P7/P8 复验使用。H05 使用专用两轮偏好更正适配器和进程内四层 Memory 回读；它证明真实模型下的 Memory 任务行为，但不替代 Redis/Chroma 远程后端验收。

## 4. Provenance

基线报告记录 Git commit/branch/dirty、复合场景目录 SHA-256、Rubric SHA-256、实验配置 SHA-256、Provider、Model、strategy arm、repetition、scenario/run ID、每场工具轨迹、EventLog 类型、Token usage、延迟、成本状态、质量分数、失败分类和错误信息。真实 Provider 未提供价格配置时，`cost_status=not_configured`，绝不写成免费或零成本；没有 usage 的 Fake 运行标为 `usage_status=unavailable`。

## 5. 可复现实验命令

```powershell
$env:PYTHONPATH='src'
python scripts/audit_strategy_quality.py --output data/eval/strategy/p0_contract_audit.json
python scripts/run_strategy_baseline.py --provider fake --output data/eval/strategy/p0_fake_baseline.json
python scripts/run_strategy_baseline.py --provider deepseek --repetitions 1 --output data/eval/strategy/p0_deepseek_baseline.json
python scripts/run_strategy_holdout.py --provider deepseek --output data/eval/strategy/p0_holdout_before.json
python -m pytest -q tests/evaluation
python -m pytest -q
```

真实命令必须使用有界场景数、超时和独立输出文件。Fake 结果只能证明离线工程回归，不能作为真实策略收益证据。

## 6. 当前 P0 解释边界

P0 的基线用于冻结“如何测量”，不是为了证明当前策略已经优秀。真实基线中的失败必须按目标理解、子目标覆盖、工具选择、证据、不确定性、最终回答或基础设施分类。历史报告中的 30/30、27/30 和 24/24 保留为历史证据，不能替代本契约下的任务质量结果。

## 7. P1 Planning 实验记录

P1 使用 `scripts/run_planning_strategy_experiment.py`，只改变
`understanding_and_plan_gate`，比较 `complexity_gate`、
`always_understand` 和 `direct_no_plan`。默认使用 9 个调参场景、每臂 3
次重复；P0 holdout 不参与调参。真实结果保存在
`data/eval/strategy/p1_planning_deepseek.json`，开发说明在
`development/strategy-p1-planning.md`。

P1 的真实实验完成了三臂配对记录。当前门控的平均质量分为 0.9204，
`always_understand` 为 0.9018，`direct_no_plan` 为 0.9043；后两者分别比
当前门控低 0.0185 和 0.0160。`direct_no_plan` 虽然减少了输入 Token 和延迟，
但出现了子目标/工具选择退化，并有一条合同+知识请求因参数修复耗尽而终止。
因此本轮没有解锁 Planning 业务策略修改，保留当前复杂度门。该结论只适用
于本轮冻结场景和模型配置，不构成普遍最优性声明。

## 8. P2/P3 结果摘要

P2 在同一长输入上比较当前 LLM 摘要、最近消息截断和结构化事实+最近消息。
三臂真实质量均为 3/3；当前摘要臂发生 1 次回退，输入 Token 和延迟高于两个
确定性基线。由于只有一个调参输入，P2 不替换现有 Context 策略。

P3 使用真实 DeepSeek 和现有 Redis/Chroma 容器做跨会话 A/B：
`session_only` 为 0/3 生命周期召回，`full_four_layer_memory` 为 3/3，另一个
user_id 的隔离均为 3/3。P3 支持保留四层 Memory，但也记录了额外 Token/延迟和
远程存储依赖；最终是否调整写入/召回策略仍需冻结 holdout 复验。

P4 将 RAG 关闭和当前 RAG 严格分臂，并额外记录独立 `rag_checks`，避免合同工具
证据被误算成知识库引用。RAG-off 为 0/9 RAG 证据支持、5/9 任务质量通过，
当前 RAG 为 9/9、9/9。该结果支持保留当前 RAG，但样本规模仍小，不能替代更广
查询集和 holdout 复验。

## 9. P5 Domain 实验记录

P5 使用 `scripts/run_domain_strategy_experiment.py`，将当前
`RentalListingRecommendationService` 与“同样硬约束过滤后按月租升序”的简单基线
进行领域隔离对比。案例和人工预先写入的参考排序规则位于
`data/eval/strategy/p5_domain_cases_v1.json`，不在运行时从当前策略生成。

8 个案例中，两臂硬约束违反率均为 0；基线平均 Top-3 质量为 0.9583、排序一致性
为 0.9167、平均质量分为 0.925，当前策略分别为 1.0、1.0 和 0.975。当前策略
在采光偏好满足率上为 0.8333，基线为 0.6667。因此保留当前领域策略，不修改
业务规则。该实验是确定性领域服务证据，不代表自然语言推荐回答质量，也不代表
普遍的市场排序真理。

## 10. P6 Failure 实验记录

P6 使用 `scripts/run_failure_strategy_experiment.py`，比较评测专用的
`direct_stop` 与当前 Runtime 循环下的 `retain_partial_and_explain`。实验使用
可重复的 S09 搜索超时、S14 知识库无匹配和 S16 公开证据超时；S08 的同名归因
与 S15 的跨会话生命周期不被伪装成同一种故障臂。

三次重复的结果显示，两臂无依据结论和不确定性处理均为 1.0；当前保留部分结果的
有用结果保留率为 0.8333，直接停止为 0.5，失败可见性均为 1.0。当前策略的
平均质量分为 1.0，直接停止也是 1.0，但当前策略平均输入 Token 为 27859、延迟
约 19684.75ms，直接停止为 17430 和 11923.614ms。结论是保留当前降级策略，
同时明确它以额外调用成本换取结果保留；不修改 Runtime。

## 11. P7 修改门与保留集复验

P7 没有发现可以只修改一个主要因素且能被当前数据充分归因的生产策略缺陷，
因此没有改动 Planning、Context、Memory、RAG、Domain 或 Runtime。使用同一冻结
保留集运行 `data/eval/strategy/p7_holdout_after.json`，10/10 执行完成，当前
质量契约的 `quality_passed` 为 0/10（P0 before 为 2/10，平均分约 0.558 对
平均分 0.6233 对 0.6017）。这被记录为真实模型波动/质量契约敏感性的风险，而不是通过改口径制造
回归通过；before/after、Rubric hash 和 holdout hash 均保留供 P8 说明。
