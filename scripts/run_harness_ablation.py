"""Compare one Harness setting at a time on fixed golden scenarios."""

import argparse
import asyncio
import json
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from run_eval import evaluate_case, scenario_ids
from rentalmind.capabilities import vetting
from rentalmind.context.providers.capabilities import CapabilityCatalogProvider
from rentalmind.evaluation.runner import load_catalog
from rentalmind.evaluation.scripted import GoldenScript
from rentalmind.llm.providers.deepseek import DeepSeekAnthropicAdapter


class NoSkillScript(GoldenScript):
    def actions(self):
        return tuple(action for action in super().actions() if action[0] != "load_skill")


def remove_skill(assembly):
    registry = assembly.registry
    for key in list(registry._capabilities):
        if key[0] == "load_skill":
            del registry._capabilities[key]
    for provider in assembly.runtime.context_assembler.providers:
        if isinstance(provider, CapabilityCatalogProvider) and provider.system_prompt:
            provider.system_prompt = provider.system_prompt.split("Load the relevant guide on demand:")[0].rstrip()


def disable_compaction(assembly):
    assembly.runtime.context_compactor = None


def serial_vetting():
    runner = vetting.ParallelSubAgentRunner

    def serial_runner(**kwargs):
        return runner(**{**kwargs, "concurrency": 1})

    return patch.object(vetting, "ParallelSubAgentRunner", serial_runner)


async def run(mode, output):
    catalog = load_catalog()
    cases = {case["id"]: case for case in catalog["scenarios"]}
    live = DeepSeekAnthropicAdapter.from_env() if mode == "live" else None
    groups = (("Skill", ("G08", "G11"), remove_skill),
              ("Compaction", ("G20",), disable_compaction),
              ("SubAgent", ("G12",), None))
    rows = []
    lines = ["| Setting | Case | Arm | Pass | Input Token | Output Token | Active ms | Model turns |",
             "| --- | --- | --- | --- | ---: | ---: | ---: | ---: |"]
    for name, ids, transform in groups:
        for short_id in ids:
            case = cases[scenario_ids(catalog, [short_id]).pop()]
            for baseline in (True, False):
                script = NoSkillScript if name == "Skill" and not baseline else GoldenScript
                scope = serial_vetting() if name == "SubAgent" and not baseline else nullcontext()
                with scope:
                    row, trace = await evaluate_case(
                        catalog, case, live or script(case), judge_llm=live,
                        transform=None if baseline else transform,
                    )
                label = "full" if baseline else {"Skill": "off", "Compaction": "off", "SubAgent": "serial"}[name]
                usage = [item for purpose, item in row["usage"].items() if purpose != "judge"]
                inp = sum(item["input_tokens"] for item in usage) if live else "N/A"
                out = sum(item["output_tokens"] for item in usage) if live else "N/A"
                rows.append({"setting": name, "case": case["id"], "arm": label, "result": row, "purpose_trace": trace})
                lines.append(f"| {name} | {short_id} | {label} | {'PASS' if row['passed'] else 'FAIL'} | "
                             f"{inp} | {out} | {row['active_latency_ms']:.1f} | {row['model_turns']} |")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({"mode": mode, "arms": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
    markdown = "\n".join(lines) + "\n"
    output.with_suffix(".md").write_text(markdown, encoding="utf-8")
    print(markdown, end="")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("fake", "live"), default="fake")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output or Path(f"data/eval/reports/harness_ablation_{args.mode}.json")
    return asyncio.run(run(args.mode, output))


if __name__ == "__main__":
    raise SystemExit(main())
