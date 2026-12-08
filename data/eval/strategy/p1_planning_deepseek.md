# P1 Planning Strategy Experiment

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- scenarios: `9`; repetitions: `3`
- frozen factor: `understanding_and_plan_gate`
- holdout: not used for tuning

## Arm summary

| arm | quality pass | avg quality | understanding completed | plans created | model calls | input tokens | latency ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| complexity_gate | 15/27 (0.5556) | 0.9204 | 9 | 9 | 70 | 90971 | 16900.355 |
| always_understand | 13/27 (0.4815) | 0.9018 | 27 | 21 | 62 | 116668 | 15367.490 |
| direct_no_plan | 17/27 (0.6296) | 0.9043 | 0 | 0 | 63 | 52588 | 12677.107 |

## Paired comparison versus complexity_gate

- `always_understand`: quality delta `-0.0185`, quality pass delta sum `-2`, model call delta `-8`, input token delta `25697`, latency delta `-1532.865 ms`
- `direct_no_plan`: quality delta `-0.016`, quality pass delta sum `2`, model call delta `-7`, input token delta `-38383`, latency delta `-4223.248 ms`

## Interpretation guardrails

- This report measures a frozen tuning set; it does not establish generalization.
- A strategy modification is unlocked only if a paired real-model difference is supported and a single cause is identified.
- Fake results, if run, are engineering-only and are not strategy-quality evidence.
