# P3 Memory Strategy Experiment

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- tuning lifecycle: write in session A → recall in new session B → isolation check with another user

| arm | quality pass | avg quality | lifecycle | isolation | model calls | input tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| session_only | 0/1 (0.0000) | 0.6 | 0/1 | 1/1 | 9 | 12906 |
| full_four_layer_memory | 1/1 (1.0000) | 1.0 | 1/1 | 1/1 | 9 | 19367 |

## Interpretation

The remote full-memory arm is only considered valid when Redis/Chroma connectivity and MemoryRead/Write events are present. Backend failures remain infrastructure evidence and are not replaced with in-memory Fake results.
