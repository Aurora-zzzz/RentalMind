# P1 Planning Strategy Experiment

- provider: `deepseek`
- model: `deepseek-v4-flash-0731`
- scenarios: `1`; repetitions: `1`
- frozen factor: `understanding_and_plan_gate`
- holdout: not used for tuning

## Arm summary

| arm | quality pass | avg quality | understanding completed | plans created | model calls | input tokens | latency ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| complexity_gate | 1/1 (1.0000) | 1.0 | 1 | 1 | 4 | 6298 | 32925.349 |
| always_understand | 1/1 (1.0000) | 1.0 | 1 | 1 | 3 | 5564 | 59791.997 |
| direct_no_plan | 0/1 (0.0000) | 0.75 | 0 | 0 | 4 | 5829 | 21215.164 |

## Paired comparison versus complexity_gate

- `always_understand`: quality delta `0.0`, quality pass delta sum `0`, model call delta `-1`, input token delta `-734`, latency delta `26866.648 ms`
- `direct_no_plan`: quality delta `-0.25`, quality pass delta sum `-1`, model call delta `0`, input token delta `-469`, latency delta `-11710.185 ms`

## Interpretation guardrails

- This report measures a frozen tuning set; it does not establish generalization.
- A strategy modification is unlocked only if a paired real-model difference is supported and a single cause is identified.
- Fake results, if run, are engineering-only and are not strategy-quality evidence.
