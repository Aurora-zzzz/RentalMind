# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

# RentalMind Runtime Evaluation

- 通过：2/6（33.3%）；跳过：0
- 生成时间：2026-10-25T20:49:02.894007+00:00
- 基线状态：not_established

## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 1.0000 |
| groundedness | 0.8333 |
| overall | 0.6250 |
| task_completion | 0.3333 |
| tool_correctness | 0.3333 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S12_contract_without_listing | PASS | review_rental_contract | - |
| S17_search_without_ranking | PASS | search_rental_listings | - |
| S24_same_name_evidence_guard | FAIL | - | model protocol error: Anthropic response contained no text or tool use |
| S25_dispute_summary | FAIL | create_rental_dispute_summary, create_rental_dispute_summary, create_rental_dispute_summary | - |
| S26_independent_multi_intent | FAIL | - | model protocol error: Anthropic response contained no text or tool use |
| S28_search_then_recommend | FAIL | - | model protocol error: Anthropic response contained no text or tool use |
