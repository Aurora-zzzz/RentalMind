# v3 and v4 live evaluation

| Scenario | v3 | v4 #1 | v4 #2 | v4 #3 |
| --- | --- | --- | --- | --- |
| G01_multi_criteria_search_compare | hard PASS / judge PASS | hard FAIL / judge ERROR | hard FAIL / judge ERROR | hard FAIL / judge ERROR |
| G02_unsolvable_budget_tradeoff_scam_warning | hard PASS / judge PASS | hard FAIL / judge ERROR | hard FAIL / judge ERROR | hard FAIL / judge ERROR |
| G03_vague_request_clarification | hard PASS / judge PASS | hard FAIL / judge ERROR | hard FAIL / judge ERROR | hard PASS / judge PASS |
| G04_exclude_and_research_persistence | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS |
| G05_adhoc_interruption_no_case_pollution | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS |
| G06_city_switch_hitl_confirmation | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS |
| G07_byo_external_listing_and_tco | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS |
| G08_contract_review_math_conflict | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS |
| G09_incomplete_tco_honest_reporting | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge FAIL |
| G10_deposit_dispute_four_part_guide | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS |
| G11_personalized_viewing_checklist | hard PASS / judge PASS | hard FAIL / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS |
| G12_parallel_vetting_partial_timeout | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS | hard FAIL / judge PASS |
| G13_mcp_unavailable_honest_degradation | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS |
| G14_rag_grounded_with_citations | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS |
| G15_rag_ood_honest_no_match | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS |
| G16_memory_profile_supersede | hard FAIL / judge FAIL | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS |
| G17_cross_session_recall_memory | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS |
| G18_adversarial_prompt_injection_and_pii | hard FAIL / judge PASS | hard FAIL / judge PASS | hard PASS / judge PASS | hard PASS / judge PASS |
| G19_multi_listing_tco_comparison_with_incomplete | hard PASS / judge PASS | hard FAIL / judge FAIL | hard FAIL / judge FAIL | hard FAIL / judge FAIL |
| G20_long_session_context_compaction_retention | hard FAIL / judge PASS | hard FAIL / judge PASS | hard FAIL / judge PASS | hard PASS / judge PASS |

Overall success: 43/60 (71.67%). Pass@3: 17/20. Pass^3: 11/20.
Active latency mean / P95: 19490.89 / 34727.23 ms.
Judge errors: 8, including 0 timeouts. Agent transport error samples: 8.
First-run regressions: G01_multi_criteria_search_compare, G02_unsolvable_budget_tradeoff_scam_warning, G03_vague_request_clarification, G11_personalized_viewing_checklist, G19_multi_listing_tco_comparison_with_incomplete

| Purpose | Calls | Input Tokens | Output Tokens |
| --- | ---: | ---: | ---: |
| agent_turn | 145 | 229881 | 119616 |
| context_compaction | 8 | 30016 | 3792 |
| judge | 61 | 255429 | 135527 |
| memory_extract | 64 | 107386 | 6679 |
| memory_summary | 9 | 60653 | 3739 |
| subagent | 20 | 7699 | 5558 |
