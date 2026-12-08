# DeepSeek Stability Panel

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- repetitions: `3` per scenario
- memory_mode: `none`
- cost_status: `not_configured`

- 通过：24/24（100.0%）

## 场景聚合

| 场景 | 重复次数 | 通过 | 通过率 | 平均延迟(ms) | 最大延迟(ms) |
|---|---:|---:|---:|---:|---:|
| S01_recommend_budget_lighting | 3 | 3 | 100.0% | 8163.6 | 8288.0 |
| S04_exclude_listing | 3 | 3 | 100.0% | 26453.6 | 33971.4 |
| S06_text_risk_boundary | 3 | 3 | 100.0% | 6446.3 | 7510.7 |
| S13_contract_rag_on_demand | 3 | 3 | 100.0% | 10292.1 | 10855.0 |
| S21_contract_after_recommendation | 3 | 3 | 100.0% | 25211.2 | 33466.8 |
| S24_same_name_evidence_guard | 3 | 3 | 100.0% | 17451.0 | 19671.4 |
| S26_independent_multi_intent | 3 | 3 | 100.0% | 17605.0 | 20902.5 |
| S28_search_then_recommend | 3 | 3 | 100.0% | 31683.0 | 40530.5 |

## 每次运行

# RentalMind Runtime Evaluation

- 通过：24/24（100.0%）；跳过：0
- 生成时间：2026-10-26T05:59:47.007955+00:00
- 基线状态：not_established

## 执行统计

| 计数 | 值 |
| --- | ---: |
| budget_rejections | 0 |
| corrected_successes | 1 |
| duplicate_rejections | 0 |
| model_calls_completed | 78 |
| model_requests | 78 |
| parameter_validation_rejections | 3 |
| provider_failures | 0 |
| timeouts | 0 |
| tool_executed | 46 |
| tool_execution_failures | 1 |
| tool_requests | 49 |
| tool_successes | 45 |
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
| S01_recommend_budget_lighting__r1 | PASS | recommend_rental_listings | - |
| S01_recommend_budget_lighting__r2 | PASS | recommend_rental_listings | - |
| S01_recommend_budget_lighting__r3 | PASS | recommend_rental_listings | - |
| S04_exclude_listing__r1 | PASS | recommend_rental_listings, save_rental_listing_decision, recommend_rental_listings | - |
| S04_exclude_listing__r2 | PASS | recommend_rental_listings, save_rental_listing_decision, recommend_rental_listings | - |
| S04_exclude_listing__r3 | PASS | recommend_rental_listings, save_rental_listing_decision, recommend_rental_listings | - |
| S06_text_risk_boundary__r1 | PASS | check_rental_listing_risk | - |
| S06_text_risk_boundary__r2 | PASS | check_rental_listing_risk | - |
| S06_text_risk_boundary__r3 | PASS | check_rental_listing_risk | - |
| S13_contract_rag_on_demand__r1 | PASS | review_rental_contract, search_rental_knowledge | - |
| S13_contract_rag_on_demand__r2 | PASS | review_rental_contract, search_rental_knowledge | - |
| S13_contract_rag_on_demand__r3 | PASS | review_rental_contract, search_rental_knowledge | - |
| S21_contract_after_recommendation__r1 | PASS | recommend_rental_listings, review_rental_contract | - |
| S21_contract_after_recommendation__r2 | PASS | recommend_rental_listings, review_rental_contract | - |
| S21_contract_after_recommendation__r3 | PASS | recommend_rental_listings, review_rental_contract | - |
| S24_same_name_evidence_guard__r1 | PASS | search_public_evidence, search_public_evidence, build_listing_verification_report | - |
| S24_same_name_evidence_guard__r2 | PASS | search_public_evidence, build_listing_verification_report | - |
| S24_same_name_evidence_guard__r3 | PASS | search_public_evidence, build_listing_verification_report | - |
| S26_independent_multi_intent__r1 | PASS | check_rental_listing_risk, build_rental_viewing_checklist | - |
| S26_independent_multi_intent__r2 | PASS | check_rental_listing_risk, build_rental_viewing_checklist | - |
| S26_independent_multi_intent__r3 | PASS | check_rental_listing_risk, build_rental_viewing_checklist | - |
| S28_search_then_recommend__r1 | PASS | search_rental_listings, recommend_rental_listings | - |
| S28_search_then_recommend__r2 | PASS | search_rental_listings, recommend_rental_listings | - |
| S28_search_then_recommend__r3 | PASS | search_rental_listings, recommend_rental_listings | - |
