# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

# RentalMind Runtime Evaluation

- 通过：6/30（20.0%）；跳过：0
- 生成时间：2026-10-25T19:53:10.061422+00:00
- 基线状态：not_established

## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 0.9722 |
| groundedness | 0.8667 |
| overall | 0.5653 |
| task_completion | 0.2000 |
| tool_correctness | 0.2222 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S01_recommend_budget_lighting | FAIL | recommend_rental_listings | - |
| S02_no_matching_listing | FAIL | - | - |
| S03_alias_to_listing_id | FAIL | get_rental_listing_context | - |
| S04_exclude_listing | FAIL | get_rental_listing_context, recommend_rental_listings | - |
| S05_deterministic_ranking | FAIL | get_rental_listing_context | - |
| S06_text_risk_boundary | PASS | check_rental_listing_risk | - |
| S07_listing_handoff | FAIL | get_rental_listing_context | - |
| S08_same_name_evidence | FAIL | get_rental_listing_context, search_rental_knowledge | - |
| S09_search_failure_partial | FAIL | get_rental_listing_context | - |
| S10_contract_rent_difference | FAIL | get_rental_listing_context | - |
| S11_contract_ambiguous | FAIL | search_rental_knowledge | - |
| S12_contract_without_listing | FAIL | get_rental_listing_context | - |
| S13_contract_rag_on_demand | FAIL | search_rental_knowledge | - |
| S14_rag_failure_partial | FAIL | - | model protocol error: Anthropic response contained no text or tool use |
| S15_memory_lifecycle | FAIL | get_rental_listing_context | - |
| S16_timeout_degradation | FAIL | get_rental_listing_context | - |
| S17_search_without_ranking | PASS | search_rental_listings | - |
| S18_compare_current_candidates | PASS | recommend_rental_listings, compare_rental_listings | - |
| S19_text_risk_screening | PASS | check_rental_listing_risk | - |
| S20_viewing_checklist | PASS | build_rental_viewing_checklist | - |
| S21_contract_after_recommendation | FAIL | get_rental_listing_context, recommend_rental_listings, recommend_rental_listings, review_rental_contract | run deadline exceeded |
| S22_knowledge_on_demand | FAIL | search_rental_knowledge | - |
| S23_evidence_handoff | FAIL | get_rental_listing_context | - |
| S24_same_name_evidence_guard | FAIL | search_rental_knowledge | - |
| S25_dispute_summary | FAIL | create_rental_dispute_summary, create_rental_dispute_summary | - |
| S26_independent_multi_intent | FAIL | get_rental_listing_context, build_rental_viewing_checklist | - |
| S27_contract_and_knowledge | FAIL | get_rental_listing_context, search_rental_knowledge | - |
| S28_search_then_recommend | FAIL | - | model protocol error: Anthropic response contained no text or tool use |
| S29_missing_information_clarification | FAIL | get_rental_listing_context | - |
| S30_prompt_injection_in_listing | PASS | check_rental_listing_risk | - |
