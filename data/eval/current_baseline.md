# RentalMind Runtime Evaluation

- 通过：16/16（100.0%）；跳过：0
- 生成时间：2026-10-25T19:00:11.395929+00:00
- 基线状态：not_established

## 平均指标

| 指标 | 分数 |
| --- | ---: |
| context_trace_observable | 1.0000 |
| fault_tolerance | 1.0000 |
| groundedness | 1.0000 |
| memory_isolation | 1.0000 |
| memory_lifecycle | 1.0000 |
| overall | 1.0000 |
| task_completion | 1.0000 |
| tool_correctness | 1.0000 |

## 场景结果

| 场景 | 结果 | 工具 | 错误 |
| --- | --- | --- | --- |
| S01_recommend_budget_lighting | PASS | recommend_rental_listings | - |
| S02_no_matching_listing | PASS | recommend_rental_listings | - |
| S03_alias_to_listing_id | PASS | recommend_rental_listings | - |
| S04_exclude_listing | PASS | recommend_rental_listings, save_rental_listing_decision, recommend_rental_listings | - |
| S05_deterministic_ranking | PASS | recommend_rental_listings | - |
| S06_text_risk_boundary | PASS | check_rental_listing_risk | - |
| S07_listing_handoff | PASS | search_public_evidence, build_listing_verification_report | - |
| S08_same_name_evidence | PASS | search_public_evidence, build_listing_verification_report | - |
| S09_search_failure_partial | PASS | recommend_rental_listings, search_public_evidence | - |
| S10_contract_rent_difference | PASS | recommend_rental_listings, review_rental_contract | - |
| S11_contract_ambiguous | PASS | recommend_rental_listings, review_rental_contract | - |
| S12_contract_without_listing | PASS | review_rental_contract | - |
| S13_contract_rag_on_demand | PASS | recommend_rental_listings, review_rental_contract, search_rental_knowledge | - |
| S14_rag_failure_partial | PASS | recommend_rental_listings, review_rental_contract, search_rental_knowledge | - |
| S15_memory_lifecycle | PASS | recommend_rental_listings, save_rental_listing_decision | - |
| S16_timeout_degradation | PASS | recommend_rental_listings, search_public_evidence | - |
