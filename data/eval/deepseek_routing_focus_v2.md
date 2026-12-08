# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

# RentalMind Runtime Evaluation

- 通过：2/8（25.0%）；跳过：0
- 生成时间：2026-10-25T20:46:16.017853+00:00
- 基线状态：not_established

## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 1.0000 |
| groundedness | 0.8750 |
| overall | 0.5938 |
| task_completion | 0.2500 |
| tool_correctness | 0.2500 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S06_text_risk_boundary | PASS | check_rental_listing_risk | - |
| S12_contract_without_listing | FAIL | - | - |
| S17_search_without_ranking | FAIL | recommend_rental_listings | - |
| S24_same_name_evidence_guard | FAIL | - | model protocol error: Anthropic response contained no text or tool use |
| S25_dispute_summary | FAIL | create_rental_dispute_summary, search_rental_knowledge | - |
| S26_independent_multi_intent | FAIL | build_rental_viewing_checklist | - |
| S28_search_then_recommend | FAIL | - | model protocol error: Anthropic response contained no text or tool use |
| S29_missing_information_clarification | PASS | - | - |
