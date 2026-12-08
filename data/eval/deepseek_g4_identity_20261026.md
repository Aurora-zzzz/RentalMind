# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

# RentalMind Runtime Evaluation

- 通过：2/2（100.0%）；跳过：0
- 生成时间：2026-10-26T04:14:30.717918+00:00
- 基线状态：not_established

## 执行统计

| 计数 | 值 |
| --- | ---: |
| budget_rejections | 0 |
| corrected_successes | 0 |
| duplicate_rejections | 0 |
| model_calls_completed | 7 |
| model_requests | 7 |
| parameter_validation_rejections | 0 |
| provider_failures | 1 |
| timeouts | 0 |
| tool_executed | 4 |
| tool_execution_failures | 0 |
| tool_requests | 4 |
| tool_successes | 3 |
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
| S03_alias_to_listing_id | PASS | get_rental_listing_context | - |
| S04_exclude_listing | PASS | recommend_rental_listings, save_rental_listing_decision, recommend_rental_listings | - |
