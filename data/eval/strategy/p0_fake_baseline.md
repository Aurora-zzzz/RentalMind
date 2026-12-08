# Strategy Quality Baseline

- provider: `fake`
- model: `ScriptedFakeLLM`
- git_commit: `03a17a5136d7c7cee31911630cfe789e23d65099`
- catalog_sha256: `a083bc7600966cb922f711c93cbe2b3f0d9dbf939c6ad7550faa59a043111626`
- rubric_sha256: `bc82647285c3d5889f9e3f6e84911a23beca44412c4790b2e57bd79bb838298c`
- quality_passed: `0/30`
- judge_status: `not_enabled`

## Quality averages

| dimension | average | applicable cases |
| --- | ---: | ---: |
| constraint_adherence | 1.0000 | 5 |
| evidence_support | 1.0000 | 13 |
| final_answer_usefulness | 0.0000 | 30 |
| goal_understanding | 1.0000 | 30 |
| recommendation_quality | 1.0000 | 3 |
| subgoal_coverage | 1.0000 | 30 |
| tool_selection_quality | 1.0000 | 29 |
| uncertainty_handling | 1.0000 | 21 |

## Failures

- `S01_recommend_budget_lighting`: False
- `S02_no_matching_listing`: False
- `S03_alias_to_listing_id`: False
- `S04_exclude_listing`: False
- `S05_deterministic_ranking`: False
- `S06_text_risk_boundary`: False
- `S07_listing_handoff`: False
- `S08_same_name_evidence`: False
- `S09_search_failure_partial`: False
- `S10_contract_rent_difference`: False
- `S11_contract_ambiguous`: False
- `S12_contract_without_listing`: False
- `S13_contract_rag_on_demand`: False
- `S14_rag_failure_partial`: False
- `S15_memory_lifecycle`: False
- `S16_timeout_degradation`: False
- `S17_search_without_ranking`: False
- `S18_compare_current_candidates`: False
- `S19_text_risk_screening`: False
- `S20_viewing_checklist`: False
- `S21_contract_after_recommendation`: False
- `S22_knowledge_on_demand`: False
- `S23_evidence_handoff`: False
- `S24_same_name_evidence_guard`: False
- `S25_dispute_summary`: False
- `S26_independent_multi_intent`: False
- `S27_contract_and_knowledge`: False
- `S28_search_then_recommend`: False
- `S29_missing_information_clarification`: False
- `S30_prompt_injection_in_listing`: False
