# Strategy Quality Baseline

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- git_commit: `03a17a5136d7c7cee31911630cfe789e23d65099`
- catalog_sha256: `a083bc7600966cb922f711c93cbe2b3f0d9dbf939c6ad7550faa59a043111626`
- rubric_sha256: `bc82647285c3d5889f9e3f6e84911a23beca44412c4790b2e57bd79bb838298c`
- experiment_config_sha256: `1303240b86b74b6070582d4bffb48a9250c2d4fd66bde8f9d60e82e78b40f36a`
- quality_passed: `16/30`
- judge_status: `not_enabled`
- failure_taxonomy: `task_quality=14, engineering_contract=2`
- usage: `82 model calls, 87861 input tokens, 32623 output tokens`
- cost_status: `not_configured`

## Quality averages

| dimension | average | applicable cases |
| --- | ---: | ---: |
| constraint_adherence | 1.0000 | 5 |
| evidence_support | 0.9231 | 13 |
| final_answer_usefulness | 0.5667 | 30 |
| goal_understanding | 1.0000 | 30 |
| recommendation_quality | 1.0000 | 3 |
| subgoal_coverage | 1.0000 | 30 |
| tool_selection_quality | 1.0000 | 29 |
| uncertainty_handling | 1.0000 | 21 |

## Failures

- `S06_text_risk_boundary`: False
- `S07_listing_handoff`: False
- `S08_same_name_evidence`: False
- `S09_search_failure_partial`: False
- `S10_contract_rent_difference`: False
- `S11_contract_ambiguous`: False
- `S12_contract_without_listing`: False
- `S14_rag_failure_partial`: False
- `S17_search_without_ranking`: False
- `S22_knowledge_on_demand`: False
- `S23_evidence_handoff`: False
- `S24_same_name_evidence_guard`: False
- `S27_contract_and_knowledge`: False
- `S30_prompt_injection_in_listing`: False
