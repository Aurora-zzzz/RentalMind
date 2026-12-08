# P2 Context Strategy Experiment

- provider: `fake`
- model: `ScriptedFakeLLM`
- source scenario: `S01_recommend_budget_lighting` with one frozen long input
- holdout: not used

| arm | quality pass | avg quality | compactions | fallback | input tokens | latency ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| current_compactor | 0/1 (0.0000) | 0.8333 | 1 | 0 | None | 32.366 |
| recent_message_truncate | 0/1 (0.0000) | 0.8333 | 1 | 0 | None | 26.694 |
| structured_facts_plus_recent | 0/1 (0.0000) | 0.8333 | 1 | 0 | None | 28.861 |

## Interpretation

The experiment is intentionally small and does not unlock a production context rewrite. Any failure remains in the JSON result and must be classified before later tuning.
