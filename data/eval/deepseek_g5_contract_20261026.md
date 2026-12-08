# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

# RentalMind Runtime Evaluation

- 通过：2/7（28.6%）；跳过：0
- 生成时间：2026-10-26T04:23:32.612331+00:00
- 基线状态：not_established

## 执行统计

| 计数 | 值 |
| --- | ---: |
| budget_rejections | 0 |
| corrected_successes | 0 |
| duplicate_rejections | 0 |
| model_calls_completed | 14 |
| model_requests | 14 |
| parameter_validation_rejections | 0 |
| provider_failures | 0 |
| timeouts | 0 |
| tool_executed | 7 |
| tool_execution_failures | 0 |
| tool_requests | 7 |
| tool_successes | 7 |
## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 1.0000 |
| groundedness | 1.0000 |
| overall | 0.6786 |
| task_completion | 0.2857 |
| tool_correctness | 0.4286 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S10_contract_rent_difference | PASS | review_rental_contract | - |
| S11_contract_ambiguous | FAIL | review_rental_contract | - |
| S12_contract_without_listing | PASS | review_rental_contract | - |
| S13_contract_rag_on_demand | FAIL | - | - |
| S14_rag_failure_partial | FAIL | review_rental_contract | - |
| S21_contract_after_recommendation | FAIL | recommend_rental_listings, review_rental_contract, search_rental_knowledge | - |
| S27_contract_and_knowledge | FAIL | - | - |
