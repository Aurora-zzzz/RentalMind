# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

# RentalMind Runtime Evaluation

- 通过：0/3（0.0%）；跳过：0
- 生成时间：2026-10-26T03:59:49.931602+00:00
- 基线状态：not_established

## 执行统计

| 计数 | 值 |
| --- | ---: |
| budget_rejections | 1 |
| corrected_successes | 0 |
| duplicate_rejections | 0 |
| model_calls_completed | 7 |
| model_requests | 7 |
| parameter_validation_rejections | 0 |
| provider_failures | 0 |
| timeouts | 2 |
| tool_executed | 3 |
| tool_execution_failures | 2 |
| tool_requests | 3 |
| tool_successes | 1 |
## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 0.5000 |
| groundedness | 1.0000 |
| overall | 0.3750 |
| task_completion | 0.0000 |
| tool_correctness | 0.0000 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S09_search_failure_partial | FAIL | - | - |
| S14_rag_failure_partial | FAIL | review_rental_contract | - |
| S16_timeout_degradation | FAIL | search_public_evidence, search_public_evidence, search_public_evidence | - |
