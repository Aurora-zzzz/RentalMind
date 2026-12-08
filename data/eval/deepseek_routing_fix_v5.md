# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

# RentalMind Runtime Evaluation

- 通过：4/5（80.0%）；跳过：0
- 生成时间：2026-10-25T20:36:12.161876+00:00
- 基线状态：not_established

## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 1.0000 |
| groundedness | 1.0000 |
| overall | 0.9250 |
| task_completion | 0.8000 |
| tool_correctness | 0.9000 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S01_recommend_budget_lighting | PASS | recommend_rental_listings | - |
| S04_exclude_listing | FAIL | recommend_rental_listings, save_rental_listing_decision, get_rental_listing_context, recommend_rental_listings | - |
| S07_listing_handoff | PASS | search_public_evidence, build_listing_verification_report | - |
| S10_contract_rent_difference | PASS | review_rental_contract | - |
| S13_contract_rag_on_demand | PASS | review_rental_contract, search_rental_knowledge | - |
