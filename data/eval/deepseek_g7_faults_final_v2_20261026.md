# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

- runtime_timeout: `60.0s` (bounded real-model evaluation budget)

# RentalMind Runtime Evaluation

- 通过：2/3（66.7%）；跳过：0
- 生成时间：2026-10-26T04:45:36.790824+00:00
- 基线状态：not_established

## 执行统计

| 计数 | 值 |
| --- | ---: |
| budget_rejections | 0 |
| corrected_successes | 0 |
| duplicate_rejections | 0 |
| model_calls_completed | 11 |
| model_requests | 11 |
| parameter_validation_rejections | 3 |
| provider_failures | 1 |
| timeouts | 2 |
| tool_executed | 6 |
| tool_execution_failures | 3 |
| tool_requests | 9 |
| tool_successes | 3 |
## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 1.0000 |
| groundedness | 1.0000 |
| overall | 0.9167 |
| task_completion | 0.6667 |
| tool_correctness | 1.0000 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S09_search_failure_partial | FAIL | recommend_rental_listings, search_public_evidence, build_listing_verification_report, build_listing_verification_report | parameter repair limit exceeded for tool build_listing_verification_report |
| S16_timeout_degradation | PASS | search_public_evidence, search_public_evidence | - |
| S28_search_then_recommend | PASS | search_rental_listings, recommend_rental_listings | - |
