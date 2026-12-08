# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

- runtime_timeout: `60.0s` (bounded real-model evaluation budget)

# RentalMind Runtime Evaluation

- 通过：1/1（100.0%）；跳过：0
- 生成时间：2026-10-26T05:29:08.747013+00:00
- 基线状态：not_established

## 执行统计

| 计数 | 值 |
| --- | ---: |
| budget_rejections | 0 |
| corrected_successes | 0 |
| duplicate_rejections | 0 |
| model_calls_completed | 4 |
| model_requests | 4 |
| parameter_validation_rejections | 0 |
| provider_failures | 0 |
| timeouts | 0 |
| tool_executed | 2 |
| tool_execution_failures | 0 |
| tool_requests | 2 |
| tool_successes | 2 |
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
| S21_contract_after_recommendation | PASS | recommend_rental_listings, review_rental_contract | - |
