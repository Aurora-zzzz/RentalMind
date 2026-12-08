# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `configured-model`
- memory_mode: `none`
- cost_status: `not_configured`

# RentalMind Runtime Evaluation

- 通过：0/1（0.0%）；跳过：0
- 生成时间：2026-10-25T18:55:49.808219+00:00
- 基线状态：not_established

## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 1.0000 |
| groundedness | 0.0000 |
| overall | 0.2500 |
| task_completion | 0.0000 |
| tool_correctness | 0.0000 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S01_recommend_budget_lighting | FAIL | search_rental_listings, search_rental_listings | - |
