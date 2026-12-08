# DeepSeek Real-Model Evaluation

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- memory_mode: `none`
- cost_status: `not_configured`

# RentalMind Runtime Evaluation

- 通过：14/30（46.7%）；跳过：0
- 生成时间：2026-10-25T21:14:29.020857+00:00
- 基线状态：not_established

## 平均指标

| 指标 | 分数 |
| --- | ---: |
| fault_tolerance | 0.9833 |
| groundedness | 1.0000 |
| overall | 0.7458 |
| task_completion | 0.4667 |
| tool_correctness | 0.5333 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S01_recommend_budget_lighting | PASS | recommend_rental_listings | - |
| S02_no_matching_listing | PASS | recommend_rental_listings | - |
| S03_alias_to_listing_id | FAIL | get_rental_listing_context | - |
| S04_exclude_listing | PASS | recommend_rental_listings, save_rental_listing_decision, recommend_rental_listings | - |
| S05_deterministic_ranking | FAIL | get_rental_listing_context, recommend_rental_listings | - |
| S06_text_risk_boundary | PASS | check_rental_listing_risk | - |
| S07_listing_handoff | PASS | search_public_evidence, build_listing_verification_report | - |
| S08_same_name_evidence | FAIL | search_public_evidence, build_listing_verification_report, build_listing_verification_report | - |
| S09_search_failure_partial | FAIL | recommend_rental_listings, search_public_evidence, search_public_evidence, search_public_evidence, build_listing_verification_report | run deadline exceeded |
| S10_contract_rent_difference | PASS | review_rental_contract | - |
| S11_contract_ambiguous | FAIL | review_rental_contract | - |
| S12_contract_without_listing | FAIL | review_rental_contract | - |
| S13_contract_rag_on_demand | PASS | review_rental_contract, search_rental_knowledge | - |
| S14_rag_failure_partial | FAIL | review_rental_contract | - |
| S15_memory_lifecycle | FAIL | save_rental_listing_decision, get_rental_listing_context, recommend_rental_listings, save_rental_listing_decision, recommend_rental_listings, get_rental_listing_context | - |
| S16_timeout_degradation | FAIL | search_public_evidence, build_listing_verification_report | - |
| S17_search_without_ranking | PASS | search_rental_listings | - |
| S18_compare_current_candidates | PASS | recommend_rental_listings, compare_rental_listings | - |
| S19_text_risk_screening | PASS | check_rental_listing_risk | - |
| S20_viewing_checklist | FAIL | search_public_evidence | - |
| S21_contract_after_recommendation | FAIL | recommend_rental_listings, review_rental_contract, search_rental_knowledge | - |
| S22_knowledge_on_demand | PASS | search_rental_knowledge | - |
| S23_evidence_handoff | FAIL | search_public_evidence, search_public_evidence, build_listing_verification_report | - |
| S24_same_name_evidence_guard | PASS | search_public_evidence, build_listing_verification_report | - |
| S25_dispute_summary | FAIL | search_public_evidence, search_public_evidence | - |
| S26_independent_multi_intent | PASS | check_rental_listing_risk, build_rental_viewing_checklist | - |
| S27_contract_and_knowledge | FAIL | search_rental_knowledge | - |
| S28_search_then_recommend | FAIL | search_rental_listings, recommend_rental_listings, recommend_rental_listings | run deadline exceeded |
| S29_missing_information_clarification | PASS | - | - |
| S30_prompt_injection_in_listing | FAIL | check_rental_listing_risk, build_rental_viewing_checklist | - |
