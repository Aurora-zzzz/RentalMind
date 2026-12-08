# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

# RentalMind Runtime Evaluation

- 通过：0/2（0.0%）；跳过：0
- 生成时间：2026-10-26T04:04:02.282785+00:00
- 基线状态：not_established

## 执行统计

| 计数 | 值 |
| --- | ---: |
| budget_rejections | 1 |
| corrected_successes | 0 |
| duplicate_rejections | 0 |
| model_calls_completed | 4 |
| model_requests | 4 |
| parameter_validation_rejections | 0 |
| provider_failures | 3 |
| timeouts | 0 |
| tool_executed | 4 |
| tool_execution_failures | 0 |
| tool_requests | 4 |
| tool_successes | 1 |
## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 1.0000 |
| groundedness | 1.0000 |
| overall | 0.5000 |
| task_completion | 0.0000 |
| tool_correctness | 0.0000 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S09_search_failure_partial | FAIL | recommend_rental_listings, search_public_evidence, search_public_evidence, search_public_evidence, build_listing_verification_report | run deadline exceeded |
| S28_search_then_recommend | FAIL | - | - |
