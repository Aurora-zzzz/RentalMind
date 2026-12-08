# G1：把评测变成可检查的场景契约

## 这一阶段解决什么问题

以前的评测主要问“工具列表是否完全等于预期列表”。这会把两类情况混在一起：

1. 模型真的漏掉了必需能力；
2. 模型多调用了一个允许的只读上下文能力。

G1 给每个场景增加一份执行契约，让评测器能说明“缺了什么、调用了什么不该调用的能力、顺序是否错误、是否超预算、最后是否正常收口”。

## 文件如何串起来

1. `src/rentalmind/evaluation/models.py` 定义 `Scenario` 的契约字段，并在 `EvaluationReport` 中汇总原始调用统计。
2. `src/rentalmind/evaluation/legacy.py` 把旧项目的 30 个场景解析成当前 Runtime 的 `resolved-v1` 契约；历史 `expected_tools` 不删除，只作为对照。
3. `src/rentalmind/evaluation/assertions.py` 用必需、可选、禁止和顺序规则检查实际工具轨迹。
4. `src/rentalmind/capabilities/knowledge.py` 和 `app/bootstrap.py` 暴露仅供评测 Fixture 使用的 RAG 故障注入边界，不改变默认生产行为。
5. `scripts/run_eval.py` 使用 Fake LLM 验证确定性链路；`scripts/run_deepseek_eval.py` 使用真实 DeepSeek 验证模型是否会选择正确能力。
6. `scripts/audit_eval_contracts.py` 生成所有场景的契约审计表；`scripts/classify_eval_failures.py` 只根据已有报告做保守失败分类，不伪造根因。
7. `tests/evaluation/` 覆盖契约、故障注入和统计计数；`data/eval/` 保存可复核报告。

## 初学者验收方式

在项目根目录运行：

```powershell
$env:PYTHONPATH='src'
python -m pytest tests/evaluation tests/tools -q
python scripts/audit_eval_contracts.py
python scripts/run_eval.py --memory-mode unit --output data/eval/g1_contract_baseline.json
```

看到评测测试通过、审计报告显示 30 个唯一场景、离线报告 30/30，只能说明“评测器和确定性 Fixture 工作正常”。真实模型报告必须单独查看，不能用离线结果替代。

## 当前真实证据

真实 DeepSeek 的 S09/S14/S16 定向报告保留在 `data/eval/deepseek_g1_faults_20261026.json` 和 S14 单场景报告中。S14 没有触发 RAG 是模型工具选择问题，不是把 Fixture 改成“自动发生”就能算通过；后续 G3/G6 必须继续处理。
