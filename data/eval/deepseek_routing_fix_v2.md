# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

# RentalMind Runtime Evaluation

- 通过：0/5（0.0%）；跳过：0
- 生成时间：2026-10-25T20:23:24.411252+00:00
- 基线状态：not_established

## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 1.0000 |
| groundedness | 0.8000 |
| overall | 0.5833 |
| task_completion | 0.0000 |
| tool_correctness | 0.5333 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S01_recommend_budget_lighting | FAIL | recommend_rental_listings | - |
| S04_exclude_listing | FAIL | recommend_rental_listings, save_rental_listing_decision, get_rental_listing_context | - |
| S07_listing_handoff | FAIL | search_public_evidence, build_listing_verification_report | - |
| S10_contract_rent_difference | FAIL | - | model protocol error: Anthropic response contained no text or tool use |
| S13_contract_rag_on_demand | FAIL | review_rental_contract, search_rental_knowledge | - |
