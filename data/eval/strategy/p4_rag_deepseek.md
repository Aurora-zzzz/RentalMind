# P4 RAG Strategy Experiment

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- holdout: not used

| arm | quality pass | avg quality | RAG evidence support | RAG uncertainty handling | model calls | input tokens | latency ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| rag_off | 5/9 (0.5556) | 0.8889 | 0/9 | 9/9 | 18 | 14275 | 12809.312 |
| current_rag | 9/9 (1.0000) | 1.0 | 9/9 | 9/9 | 21 | 12225 | 8751.396 |

## Interpretation

RAG retrieval success and answer quality are separate dimensions. A RAG-off answer may be fluent but cannot be counted as evidence-supported without a source.
