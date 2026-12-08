# P7 证据驱动修改与保留集复验

## 结论

P1–P6 的实验没有发现一个需要立即修改生产策略的、可被单一因素清晰归因的问题：Planning 保留复杂度门，Context 样本不足不改，Memory 保留四层，RAG 保留当前检索，Domain 保留硬约束+软偏好排序，Failure 保留部分结果并显式降级。因此 P7 没有为了“产生改动”而修改五个业务策略或 Runtime。

## 复验

```powershell
python scripts/run_strategy_holdout.py --provider deepseek --timeout-seconds 60 --memory-mode none --output data/eval/strategy/p7_holdout_after.json
```

冻结保留集运行了 10/10 个场景，没有 NOT RUN。当前质量契约的 `quality_passed` 为 0/10（P0 before 为 2/10），但平均分从 0.6017 升至 0.6233。二值 PASS 下降不能直接归因于策略回归：真实模型存在采样波动，且报告中的多个失败是回答措辞、工具轨迹和独立质量规则之间的差异；本轮没有修改策略，不能伪造为“优化成功”。

## 处理方式

- 保留 before/after 两份独立报告和相同 Rubric/holdout hash。
- 将 holdout 下降标记为需后续稳定性重复和人工校准的风险，而不是修改评分口径。
- 不删除困难样本、不降低断言、不把 Fake 结果替代真实结果。
