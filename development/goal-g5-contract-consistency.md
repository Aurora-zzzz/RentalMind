# G5：合同事实与跨工具数据一致性

## 目标

合同审查不能把文本中第一个出现的金额当成确定事实，也不能把房源演示数据、用户
提供的合同事实和 Memory 中的历史候选混为同一来源。本阶段把金额、来源、歧义和
房源身份的边界固定在 `ContractReviewWorkflow` 的结构化输出中。

## 本阶段修改

- `src/rentalmind/domain/rental/contract_review.py`
  - `ContractField` 新增 `candidates`，保留候选值、归一化值和原文片段。
  - 对“租金写了 3000 元，后面又写 3200 元”这种不重复字段标签的表达，增加
    有限的后续修正短语识别（后面又写、改为、变更为等）。
  - 只有检测到多个不同候选值时才标记 `ambiguous`；不把 S10 中逗号后的独立房源
    标价误当成合同第二个租金。
- `tests/domain/test_rental_phase8b.py`
  - 增加两个候选值和原文片段的回归断言。

## 验收

```powershell
$env:PYTHONPATH='src'
python -m pytest tests/domain/test_rental_phase8b.py tests/evaluation -q
python scripts/run_eval.py --memory-mode unit --scenario S10_contract_rent_difference `
  --scenario S11_contract_ambiguous --scenario S12_contract_without_listing `
  --scenario S13_contract_rag_on_demand --scenario S14_rag_failure_partial `
  --scenario S21_contract_after_recommendation --scenario S27_contract_and_knowledge `
  --output data/eval/g5_contract_baseline.json
docker compose run --rm rentalmind-agent-py scripts/run_deepseek_eval.py `
  --memory-mode none --scenario S11_contract_ambiguous `
  --output data/eval/deepseek_g5_s11_20261026.json
```

证据：合同和评测相关测试 20/20；离线重点场景 7/7；修复后的真实 DeepSeek S11
为 1/1。修复前的真实报告 `data/eval/deepseek_g5_contract_20261026.json` 保留了
S13、S14、S27 的工具选择失败，这些属于后继 G6 的 RAG 触发/按需检索问题，不由
本阶段放宽断言掩盖。

## 当前事实优先级

结构化比较输出保留 `listing_source`、`contract_source`、`difference` 和
`status`。用户明确提供的 `listing_snapshot` 只作为当前请求的用户事实；没有明确
房源快照或可解析会话候选时，工具返回未知/不可比较，不静默选择其他房源。

## 非目标

本阶段不实现法律结论、不调用 LLM 解析合同、不扩大金额识别为任意自然语言规则，
也不处理 RAG 工具是否被模型触发；后者由 G6 单独验收。
