# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

# RentalMind Runtime Evaluation

- 通过：0/3（0.0%）；跳过：0
- 生成时间：2026-10-25T20:51:14.619415+00:00
- 基线状态：not_established

## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 1.0000 |
| groundedness | 0.6667 |
| overall | 0.4167 |
| task_completion | 0.0000 |
| tool_correctness | 0.0000 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S24_same_name_evidence_guard | FAIL | search_rental_knowledge, search_public_evidence, build_listing_verification_report | - |
| S26_independent_multi_intent | FAIL | - | - |
| S28_search_then_recommend | FAIL | recommend_rental_listings, recommend_rental_listings, recommend_rental_listings, search_rental_listings, search_rental_listings, search_rental_listings, recommend_rental_listings | maximum failed tool calls exceeded |
