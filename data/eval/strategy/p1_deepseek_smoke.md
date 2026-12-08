# P1 Planning Strategy Experiment

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- scenarios: `1`; repetitions: `1`
- frozen factor: `understanding_and_plan_gate`
- holdout: not used for tuning

## Arm summary

| arm | quality pass | avg quality | understanding completed | plans created | model calls | input tokens | latency ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| complexity_gate | 0/1 (0.0000) | 0.25 | 1 | 1 | 0 | None | 2227.482 |
| always_understand | 0/1 (0.0000) | 0.25 | 1 | 1 | 0 | None | 2056.554 |
| direct_no_plan | 0/1 (0.0000) | 0.25 | 0 | 0 | 0 | None | 2054.811 |

## Paired comparison versus complexity_gate

- `always_understand`: quality delta `0.0`, quality pass delta sum `0`, model call delta `0`, input token delta `None`, latency delta `-170.928 ms`
- `direct_no_plan`: quality delta `0.0`, quality pass delta sum `0`, model call delta `0`, input token delta `None`, latency delta `-172.671 ms`

## Interpretation guardrails

- This report measures a frozen tuning set; it does not establish generalization.
- A strategy modification is unlocked only if a paired real-model difference is supported and a single cause is identified.
- Fake results, if run, are engineering-only and are not strategy-quality evidence.
