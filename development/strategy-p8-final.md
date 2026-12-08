# P8 最终实验报告与面试交付

## 目标

把 P0–P7 的实验结果整理成可复核的证据链：策略假设、基线、单因素对照、失败归因、保留集复验和限制边界。

## 产物

- `data/eval/strategy/final_strategy_summary.json`：各阶段结果、决策、保留集 before/after、回归统计和报告 SHA-256。
- `docs/strategy-experiment-final-report.md`：面试可读的实验结论。
- `docs/strategy-evaluation-contract.md`：冻结的评分、实验和 provenance 契约。
- `development/strategy-p0-baseline.md`、`strategy-p1-planning.md`、`strategy-p2-p3.md`、`strategy-p4-rag.md`、`strategy-p5-domain.md`、`strategy-p6-failure.md`、`strategy-p7-modification.md`：逐阶段开发记录。

## 复现

```powershell
python scripts/build_strategy_final_report.py
python -m pytest -q
```

P8 不新增业务策略。它只汇总已有报告、更新交付文档，并保留真实模型的局限和未解决问题。
