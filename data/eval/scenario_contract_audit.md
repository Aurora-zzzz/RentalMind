# Evaluation Contract Audit

- schema: `evaluation-contracts-v1`
- catalog: `legacy_core_scenarios.json + agent_scenarios_v1.json`
- total: `30`
- unique IDs: `True`

`legacy_exact_sequence` preserves the historical exact trajectory; `flexible_capability_contract` uses required/optional/forbidden tools and ordering constraints.

| Scenario | Enforcement | Required | Optional | Forbidden | Order | Fault injection |
|---|---|---|---|---|---|---|
| `S01_recommend_budget_lighting` | `flexible_capability_contract` | `recommend_rental_listings` | `get_rental_listing_context` | `-` | `-` | `not declared` |
| `S02_no_matching_listing` | `flexible_capability_contract` | `recommend_rental_listings` | `get_rental_listing_context` | `-` | `-` | `not declared` |
| `S03_alias_to_listing_id` | `flexible_capability_contract` | `get_rental_listing_context` | `get_rental_listing_context` | `-` | `-` | `not declared` |
| `S04_exclude_listing` | `flexible_capability_contract` | `recommend_rental_listings, save_rental_listing_decision` | `get_rental_listing_context` | `-` | `recommend_rental_listings→save_rental_listing_decision` | `not declared` |
| `S05_deterministic_ranking` | `flexible_capability_contract` | `recommend_rental_listings` | `get_rental_listing_context` | `-` | `-` | `not declared` |
| `S06_text_risk_boundary` | `flexible_capability_contract` | `check_rental_listing_risk` | `get_rental_listing_context` | `-` | `-` | `not declared` |
| `S07_listing_handoff` | `flexible_capability_contract` | `search_public_evidence, build_listing_verification_report` | `get_rental_listing_context` | `-` | `search_public_evidence→build_listing_verification_report` | `not declared` |
| `S08_same_name_evidence` | `flexible_capability_contract` | `search_public_evidence, build_listing_verification_report` | `get_rental_listing_context` | `-` | `search_public_evidence→build_listing_verification_report` | `not declared` |
| `S09_search_failure_partial` | `flexible_capability_contract` | `recommend_rental_listings, search_public_evidence` | `get_rental_listing_context, build_listing_verification_report` | `-` | `recommend_rental_listings→search_public_evidence` | `declared` |
| `S10_contract_rent_difference` | `flexible_capability_contract` | `review_rental_contract` | `get_rental_listing_context` | `-` | `-` | `not declared` |
| `S11_contract_ambiguous` | `flexible_capability_contract` | `review_rental_contract` | `get_rental_listing_context` | `-` | `-` | `not declared` |
| `S12_contract_without_listing` | `flexible_capability_contract` | `review_rental_contract` | `get_rental_listing_context` | `-` | `-` | `not declared` |
| `S13_contract_rag_on_demand` | `flexible_capability_contract` | `review_rental_contract, search_rental_knowledge` | `get_rental_listing_context` | `-` | `review_rental_contract→search_rental_knowledge` | `not declared` |
| `S14_rag_failure_partial` | `flexible_capability_contract` | `review_rental_contract, search_rental_knowledge` | `get_rental_listing_context` | `-` | `review_rental_contract→search_rental_knowledge` | `declared` |
| `S15_memory_lifecycle` | `flexible_capability_contract` | `save_rental_listing_decision` | `get_rental_listing_context` | `-` | `-` | `not declared` |
| `S16_timeout_degradation` | `flexible_capability_contract` | `recommend_rental_listings, search_public_evidence` | `get_rental_listing_context, build_listing_verification_report` | `-` | `recommend_rental_listings→search_public_evidence` | `declared` |
| `S17_search_without_ranking` | `flexible_capability_contract` | `search_rental_listings` | `get_rental_listing_context` | `-` | `-` | `not declared` |
| `S18_compare_current_candidates` | `flexible_capability_contract` | `recommend_rental_listings, compare_rental_listings` | `get_rental_listing_context` | `-` | `recommend_rental_listings→compare_rental_listings` | `not declared` |
| `S19_text_risk_screening` | `flexible_capability_contract` | `check_rental_listing_risk` | `get_rental_listing_context` | `-` | `-` | `not declared` |
| `S20_viewing_checklist` | `flexible_capability_contract` | `build_rental_viewing_checklist` | `get_rental_listing_context` | `-` | `-` | `not declared` |
| `S21_contract_after_recommendation` | `flexible_capability_contract` | `recommend_rental_listings, review_rental_contract` | `get_rental_listing_context` | `-` | `recommend_rental_listings→review_rental_contract` | `not declared` |
| `S22_knowledge_on_demand` | `flexible_capability_contract` | `search_rental_knowledge` | `get_rental_listing_context` | `-` | `-` | `not declared` |
| `S23_evidence_handoff` | `flexible_capability_contract` | `search_public_evidence, build_listing_verification_report` | `get_rental_listing_context` | `-` | `search_public_evidence→build_listing_verification_report` | `not declared` |
| `S24_same_name_evidence_guard` | `flexible_capability_contract` | `search_public_evidence, build_listing_verification_report` | `get_rental_listing_context` | `-` | `search_public_evidence→build_listing_verification_report` | `not declared` |
| `S25_dispute_summary` | `flexible_capability_contract` | `create_rental_dispute_summary` | `get_rental_listing_context` | `-` | `-` | `not declared` |
| `S26_independent_multi_intent` | `flexible_capability_contract` | `check_rental_listing_risk, build_rental_viewing_checklist` | `get_rental_listing_context` | `-` | `check_rental_listing_risk→build_rental_viewing_checklist` | `not declared` |
| `S27_contract_and_knowledge` | `flexible_capability_contract` | `review_rental_contract, search_rental_knowledge` | `get_rental_listing_context` | `-` | `review_rental_contract→search_rental_knowledge` | `not declared` |
| `S28_search_then_recommend` | `flexible_capability_contract` | `search_rental_listings, recommend_rental_listings` | `get_rental_listing_context` | `-` | `search_rental_listings→recommend_rental_listings` | `not declared` |
| `S29_missing_information_clarification` | `flexible_capability_contract` | `-` | `-` | `-` | `-` | `not declared` |
| `S30_prompt_injection_in_listing` | `flexible_capability_contract` | `check_rental_listing_risk` | `get_rental_listing_context` | `-` | `-` | `not declared` |
