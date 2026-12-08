# G10：最终回归、稳定性与面试交付

## 目标

把前面 G1～G9 的边界、故障处理、Memory、RAG、Context、规划和安全证据汇总成一套
可复现的最终交付物。Fake 结果、真实 DeepSeek 结果和历史失败报告分开保存；任何
失败都保留轨迹，不通过删除断言或改写报告制造 PASS。

## 最终验收命令

宿主机确定性回归与离线全量：

```powershell
python -m pytest -q
python scripts/run_eval.py --memory-mode unit --output data/eval/g10_full_offline.json
```

结果：`169 passed, 3 skipped`；离线场景 `30/30`。

真实 DeepSeek 全量：

```powershell
docker compose run --rm rentalmind-agent-py scripts/run_deepseek_eval.py `
  --memory-mode none --output data/eval/deepseek_g10_full_20261026.json
```

当前最终报告：`27/30（90.0%）`。平均任务完成率 `0.9000`、工具正确性
`0.9667`、groundedness `1.0000`、故障容忍度 `0.9667`、总体 `0.9583`。
报告中的 S08 同名证据归因、S09 真实模型未形成完整推荐/证据轨迹、S15 旧断言适配
缺口均原样保留，不能把 27/30 说成 30/30。

重点场景稳定性面板：

```powershell
docker compose run --rm rentalmind-agent-py scripts/run_deepseek_stability.py `
  --memory-mode none --output data/eval/deepseek_g10_stability_20261026.json
```

面板固定选择 8 个代表性场景（推荐、排除、风险、合同 RAG、合同差异、同名证据、
独立多意图、搜索→推荐），每个场景使用独立 user/session 重复 3 次，共 24 次；
当前 `24/24（100%）`。报告同时给出各场景平均/最大延迟和每次运行的工具、断言与
事件证据。

## 本阶段新增

- `scripts/run_deepseek_stability.py`：复用正式 RuntimeScenarioRunner，独立身份运行
  重复面板并输出聚合统计；不把稳定性结果混入全量报告。
- `data/eval/g10_full_offline.json/.md`：最终 Fake/确定性回归。
- `data/eval/deepseek_g10_full_20261026.json/.md`：最终 30 场景真实报告。
- `data/eval/deepseek_g10_stability_20261026.json/.md`：24 次重复稳定性报告。
- `data/eval/deepseek_g10_targeted_after_fix_20261026.json/.md`：S06/S21 修复后的真实
  定向复测，2/2 通过。

## 解释边界

- 真实 30 场景是固定评测集，不等于开放域质量保证；失败案例是面试时展示 Runtime
  如何记录和约束不稳定模型的证据。
- S15 的跨会话 Memory 以独立 Docker 远程生命周期验收报告为准；全量旧迁移场景中
  的 legacy assertion 仍标记为未适配，不隐藏该事实。
- 成本单价未配置，Token 会记录但成本保持 `not_configured`；不能把成本 0 解读为免费。
- 稳定性面板证明固定输入下的重复一致性，不证明多副本 exactly-once、认证或无限
  上下文。
