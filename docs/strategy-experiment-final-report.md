# RentalMindAgentPy：真实模型策略评测与优化报告

## 1. 结论先行

本轮没有为了提高通过率而重写 Runtime 或业务策略。通过真实 DeepSeek 的单因素对比，得到的可复核结论是：保留当前复杂度门、四层 Memory、当前 RAG、硬约束+软偏好领域排序，以及“保留部分结果并显式降级”的故障策略；Context 样本不足以支持替换。P1–P7 的报告和原始工具轨迹均保存在 `data/eval/strategy/`。

这不是“所有场景都成功”的报告：P0 真实基线任务质量为 16/30，P1 有一条工具参数修复耗尽，P4 RAG-off 有一条合同工具错误，P7 冻结保留集严格二值 PASS 为 0/10。失败没有被删除，而是作为策略边界和下一轮优化入口保留。

## 2. 实验设计

- P0 冻结工程正确性与 Agent 任务质量两层指标、六类策略矩阵、10 个保留案例和 provenance。
- 每个策略只改变一个主要因素，固定 Provider、模型、输入、工具注册和运行边界。
- 真实 DeepSeek 报告与 Fake/offline 回归分开；缺少价格配置时只记录 Token，`cost_status=not_configured`。
- 质量维度以确定性结构化规则为主；未校准的 LLM-as-Judge 没有被用作唯一 PASS/FAIL 依据。

## 3. 结果摘要

| 阶段 | 对比 | 主要结果 | 决策 |
| --- | --- | --- | --- |
| P1 Planning | complexity gate / always understand / direct no-plan，各 27 次 | 当前门控平均质量 0.9204；always 0.9018 且多 25,697 输入 Token；direct 0.9043、少 38,383 Token 但出现退化和 1 次参数修复耗尽 | 保留复杂度门 |
| P2 Context | 当前 LLM 摘要 / 最近消息截断 / 结构化事实+最近消息，各 3 次 | 三臂质量均 3/3；当前摘要有回退且成本高；只有一个长输入，证据不足 | 不替换当前策略 |
| P3 Memory | session-only / full four-layer，各 3 次 | 生命周期 0/3 vs 3/3；用户隔离均 3/3；四层 Memory 多 14,923 输入 Token、约 5.6 秒平均延迟 | 保留四层 Memory |
| P4 RAG | rag-off / current-rag，各 9 次 | RAG 证据支持 0/9 vs 9/9；任务质量 5/9 vs 9/9；当前 RAG 延迟更低 | 保留当前 RAG |
| P5 Domain | 按租金升序基线 / 当前领域策略，8 案例 | 硬约束违反率均 0；Top-3 0.9583 vs 1.0；排序一致性 0.9167 vs 1.0；采光偏好 0.6667 vs 0.8333 | 保留当前领域规则 |
| P6 Failure | direct-stop / retain-partial，各 9 次 | 有用结果保留率 0.5 vs 0.8333；失败可见性和不确定性安全均 1.0；保留部分结果成本更高 | 保留显式降级策略 |

## 4. 保留集复验

冻结保留集 10/10 执行完成。P0 before 的严格二值质量 PASS 为 2/10，P7 after 为 0/10；平均质量分从 0.6017 升至 0.6233。二值 PASS 的下降不能被解释为生产策略回归，因为 P7 没有修改策略，且真实模型输出存在采样波动。这个结果暴露了当前评分契约对措辞和工具轨迹敏感，需要后续做重复稳定性和小规模人工校准，而不是修改口径制造通过。

## 5. 可靠性和成本边界

- P0 真实基线模型调用和 Token 使用已记录；DeepSeek 价格未配置，不虚构人民币成本。
- P1/P4/P6 保留了真实错误、超时、参数修复耗尽和工具轨迹。
- P3 使用现有 Redis/Chroma 容器完成真实远程 Memory 实验；P7 的 H05 专用 holdout 仍是注入式生命周期 Runner，不能宣称远程后端 holdout。
- P2 只有一个长上下文输入，不能据此证明某个压缩策略普遍优于其他策略。

## 6. 下一步而不是隐藏的问题

1. 扩大 Context 和 RAG 的高质量 tuning/holdout 样本，并固定重复次数。
2. 对关键自然语言维度做小规模人工校准，再评估是否引入 advisory LLM-as-Judge。
3. 为 Memory holdout 增加真实 Redis/Chroma 专用生命周期 Runner，同时保持用户隔离和清理策略。
4. 继续保留工程正确性与任务质量分离，不能用 184 个单元测试通过替代 Agent 语义质量结论。

## 7. 可复核文件

- `data/eval/strategy/final_strategy_summary.json`
- `data/eval/strategy/p0_deepseek_baseline.json`
- `data/eval/strategy/p1_planning_deepseek.json`
- `data/eval/strategy/p2_context_deepseek.json`
- `data/eval/strategy/p3_memory_deepseek.json`
- `data/eval/strategy/p4_rag_deepseek.json`
- `data/eval/strategy/p5_domain_comparison.json`
- `data/eval/strategy/p6_failure_deepseek.json`
- `data/eval/strategy/p0_holdout_before.json`
- `data/eval/strategy/p7_holdout_after.json`
