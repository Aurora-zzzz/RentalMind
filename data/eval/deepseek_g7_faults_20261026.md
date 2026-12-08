# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

# RentalMind Runtime Evaluation

- 通过：0/3（0.0%）；跳过：0
- 生成时间：2026-10-26T04:37:39.279555+00:00
- 基线状态：not_established

## 执行统计

| 计数 | 值 |
| --- | ---: |
| budget_rejections | 1 |
| corrected_successes | 0 |
| duplicate_rejections | 0 |
| model_calls_completed | 9 |
| model_requests | 10 |
| parameter_validation_rejections | 0 |
| provider_failures | 6 |
| timeouts | 2 |
| tool_executed | 11 |
| tool_execution_failures | 2 |
| tool_requests | 11 |
| tool_successes | 3 |
## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 0.8333 |
| groundedness | 1.0000 |
| overall | 0.4583 |
| task_completion | 0.0000 |
| tool_correctness | 0.0000 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S09_search_failure_partial | FAIL | recommend_rental_listings, search_public_evidence, search_public_evidence, search_public_evidence, build_listing_verification_report, search_public_evidence, search_public_evidence, search_public_evidence, search_public_evidence | maximum tool calls exceeded |
| S16_timeout_degradation | FAIL | search_public_evidence, search_public_evidence | - |
| S28_search_then_recommend | FAIL | search_rental_listings | model protocol error: Anthropic response contained no text or tool use |
