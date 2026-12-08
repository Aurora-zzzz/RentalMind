# P2 Context Strategy Experiment

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- source scenario: `S01_recommend_budget_lighting` with one frozen long input
- holdout: not used

| arm | quality pass | avg quality | compactions | fallback | input tokens | latency ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| current_compactor | 3/3 (1.0000) | 1.0 | 2 | 1 | 13770 | 30324.185 |
| recent_message_truncate | 3/3 (1.0000) | 1.0 | 3 | 0 | 5495 | 9015.801 |
| structured_facts_plus_recent | 3/3 (1.0000) | 1.0 | 3 | 0 | 8803 | 9374.311 |

## Interpretation

The experiment is intentionally small and does not unlock a production context rewrite. Any failure remains in the JSON result and must be classified before later tuning.
