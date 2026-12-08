# P1 Planning Strategy Experiment

- provider: `fake`
- model: `ScriptedFakeLLM`
- scenarios: `2`; repetitions: `1`
- frozen factor: `understanding_and_plan_gate`
- holdout: not used for tuning

## Arm summary

| arm | quality pass | avg quality | understanding completed | plans created | model calls | input tokens | latency ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| complexity_gate | 0/2 (0.0000) | 0.75 | 1 | 1 | 0 | None | 28.759 |
| always_understand | 0/2 (0.0000) | 0.75 | 2 | 2 | 0 | None | 19.703 |
| direct_no_plan | 0/2 (0.0000) | 0.75 | 0 | 0 | 0 | None | 17.551 |

## Paired comparison versus complexity_gate

- `always_understand`: quality delta `0.0`, quality pass delta sum `0`, model call delta `0`, input token delta `None`, latency delta `-9.056 ms`
- `direct_no_plan`: quality delta `0.0`, quality pass delta sum `0`, model call delta `0`, input token delta `None`, latency delta `-11.208 ms`

## Interpretation guardrails

- This report measures a frozen tuning set; it does not establish generalization.
- A strategy modification is unlocked only if a paired real-model difference is supported and a single cause is identified.
- Fake results, if run, are engineering-only and are not strategy-quality evidence.
