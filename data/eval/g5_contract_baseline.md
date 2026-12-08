# RentalMind Runtime Evaluation

- 通过：7/7（100.0%）；跳过：0
- 生成时间：2026-10-26T04:21:27.608386+00:00
- 基线状态：not_established

## 执行统计

| 计数 | 值 |
| --- | ---: |
| budget_rejections | 0 |
| corrected_successes | 0 |
| duplicate_rejections | 0 |
| model_calls_completed | 18 |
| model_requests | 18 |
| parameter_validation_rejections | 0 |
| provider_failures | 0 |
| timeouts | 0 |
| tool_executed | 11 |
| tool_execution_failures | 0 |
| tool_requests | 11 |
| tool_successes | 11 |
## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 1.0000 |
| groundedness | 1.0000 |
| overall | 1.0000 |
| task_completion | 1.0000 |
| tool_correctness | 1.0000 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S10_contract_rent_difference | PASS | review_rental_contract | - |
| S11_contract_ambiguous | PASS | review_rental_contract | - |
| S12_contract_without_listing | PASS | review_rental_contract | - |
| S13_contract_rag_on_demand | PASS | review_rental_contract, search_rental_knowledge | - |
| S14_rag_failure_partial | PASS | review_rental_contract, search_rental_knowledge | - |
| S21_contract_after_recommendation | PASS | recommend_rental_listings, review_rental_contract | - |
| S27_contract_and_knowledge | PASS | review_rental_contract, search_rental_knowledge | - |
