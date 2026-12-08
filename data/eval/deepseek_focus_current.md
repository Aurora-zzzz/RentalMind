# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

# RentalMind Runtime Evaluation

- 通过：2/3（66.7%）；跳过：0
- 生成时间：2026-10-25T21:03:18.199005+00:00
- 基线状态：not_established

## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 1.0000 |
| groundedness | 1.0000 |
| overall | 0.8333 |
| task_completion | 0.6667 |
| tool_correctness | 0.6667 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S24_same_name_evidence_guard | PASS | search_public_evidence, build_listing_verification_report | - |
| S26_independent_multi_intent | PASS | check_rental_listing_risk, build_rental_viewing_checklist | - |
| S28_search_then_recommend | FAIL | search_rental_listings, recommend_rental_listings, recommend_rental_listings | run deadline exceeded |
