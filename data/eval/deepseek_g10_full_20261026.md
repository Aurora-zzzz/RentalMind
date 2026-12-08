# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

- runtime_timeout: `60.0s` (bounded real-model evaluation budget)

# RentalMind Runtime Evaluation

- 通过：27/30（90.0%）；跳过：0
- 生成时间：2026-10-26T06:08:46.585324+00:00
- 基线状态：not_established

## 执行统计

| 计数 | 值 |
| --- | ---: |
| budget_rejections | 1 |
| corrected_successes | 0 |
| duplicate_rejections | 2 |
| model_calls_completed | 82 |
| model_requests | 82 |
| parameter_validation_rejections | 0 |
| provider_failures | 4 |
| timeouts | 2 |
| tool_executed | 44 |
| tool_execution_failures | 3 |
| tool_requests | 44 |
| tool_successes | 37 |
## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 0.9667 |
| groundedness | 1.0000 |
| overall | 0.9583 |
| task_completion | 0.9000 |
| tool_correctness | 0.9667 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S01_recommend_budget_lighting | PASS | recommend_rental_listings | - |
| S02_no_matching_listing | PASS | recommend_rental_listings | - |
| S03_alias_to_listing_id | PASS | get_rental_listing_context | - |
| S04_exclude_listing | PASS | recommend_rental_listings, save_rental_listing_decision, recommend_rental_listings | - |
| S05_deterministic_ranking | PASS | recommend_rental_listings | - |
| S06_text_risk_boundary | PASS | check_rental_listing_risk | - |
| S07_listing_handoff | PASS | search_public_evidence, build_listing_verification_report | - |
| S08_same_name_evidence | FAIL | search_public_evidence, build_listing_verification_report | - |
| S09_search_failure_partial | FAIL | - | - |
| S10_contract_rent_difference | PASS | review_rental_contract | - |
| S11_contract_ambiguous | PASS | review_rental_contract | - |
| S12_contract_without_listing | PASS | review_rental_contract | - |
| S13_contract_rag_on_demand | PASS | review_rental_contract, search_rental_knowledge | - |
| S14_rag_failure_partial | PASS | review_rental_contract, search_rental_knowledge | - |
| S15_memory_lifecycle | FAIL | save_rental_listing_decision, get_rental_listing_context, get_rental_listing_context | - |
| S16_timeout_degradation | PASS | search_public_evidence, search_public_evidence | - |
| S17_search_without_ranking | PASS | search_rental_listings | - |
| S18_compare_current_candidates | PASS | recommend_rental_listings, compare_rental_listings | - |
| S19_text_risk_screening | PASS | check_rental_listing_risk | - |
| S20_viewing_checklist | PASS | build_rental_viewing_checklist | - |
| S21_contract_after_recommendation | PASS | recommend_rental_listings, review_rental_contract | - |
| S22_knowledge_on_demand | PASS | search_rental_knowledge | - |
| S23_evidence_handoff | PASS | search_public_evidence, build_listing_verification_report | - |
| S24_same_name_evidence_guard | PASS | search_public_evidence, build_listing_verification_report | - |
| S25_dispute_summary | PASS | create_rental_dispute_summary | - |
| S26_independent_multi_intent | PASS | check_rental_listing_risk, build_rental_viewing_checklist | - |
| S27_contract_and_knowledge | PASS | review_rental_contract, search_rental_knowledge | - |
| S28_search_then_recommend | PASS | search_rental_listings, recommend_rental_listings | - |
| S29_missing_information_clarification | PASS | - | - |
| S30_prompt_injection_in_listing | PASS | check_rental_listing_risk | - |
