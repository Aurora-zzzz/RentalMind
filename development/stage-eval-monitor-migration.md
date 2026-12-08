# Eval 与 Monitor 迁移开发说明

这一阶段的目标不是把旧项目的代码复制过来，而是把旧项目积累的测试场景、规则和
指标，接到当前 Python Runtime 的统一事件链上。

## 1. 先迁移数据，不迁移旧执行器

旧项目的 16 个场景已经复制到：

`D:\LLM\RentalMindAgentPy\data\eval\legacy_core_scenarios.json`

它们描述了预算推荐、排除房源、风险筛查、合同审查、RAG 失败和 Memory 等行为。

执行：

```powershell
python scripts\migrate_legacy_eval.py
```

转换结果写入：

`D:\LLM\RentalMindAgentPy\data\eval\migrated_core_scenarios.json`

转换时会把旧工具名映射为当前 Tool Registry 名称。例如，旧项目的
`review_contract` 会变成当前的 `review_rental_contract`。

## 2. 当前 Eval 的逻辑链

```text
Scenario
  -> RuntimeScenarioRunner
  -> 当前 Runtime
  -> RunResult + EventLog
  -> 当前工具结果和模型消息
  -> Deterministic Assertions
  -> ScenarioResult
  -> EvaluationReport
```

关键文件：

- `src/rentalmind/evaluation/models.py`：场景、检查结果、报告的数据结构；
- `src/rentalmind/evaluation/legacy.py`：旧场景转换层；
- `src/rentalmind/evaluation/runner.py`：真正调用 Runtime 的执行器；
- `src/rentalmind/evaluation/assertions.py`：确定性断言；
- `src/rentalmind/evaluation/regression.py`：与历史基线比较；
- `src/rentalmind/evaluation/reporter.py`：JSON/Markdown 报告。

运行迁移后的离线场景：

```powershell
python scripts\run_eval.py
```

报告生成在 `data/eval/last_report.json` 和 `data/eval/last_report.md`。

S15 已接入当前 Runtime-specific Memory 生命周期断言。它不是直接写内存后检查，而是
依次执行四次真实 Runtime：推荐房源、保存排除决策、换会话询问历史原因、换用户验证
隔离。断言同时检查 Memory 写入/读取事件和注入模型的 Context Snapshot。

默认运行使用 `--memory-mode unit` 的 provider-neutral 内存替身，适合稳定离线回归；
`--memory-mode remote` 才会访问 `.env` 配置的 Redis/Chroma。远程基础设施不可用时，
结果会是 `evaluation_status=skipped_infrastructure`，不会把环境故障伪装成业务通过。

此外，Memory 候选提取器已支持把“排除 B，因为离地铁太远”拆成 value=`B`、
reason=`离地铁太远`，从而验证 S15 的真正业务语义，而不是只验证有一条空事件。

## 3. 当前 Monitor 的逻辑链

```text
EventLog
  -> TraceProjector
  -> MetricsAggregator
  -> MetricsSnapshot
  -> Prometheus / HTTP JSON
```

关键文件：

- `src/rentalmind/observability/trace.py`：从事件生成 RunTrace；
- `src/rentalmind/observability/metrics.py`：聚合运行、工具、模型和 Provider 指标；
- `src/rentalmind/observability/cost.py`：按 Token 估算成本；
- `src/rentalmind/observability/prometheus.py`：生成 Prometheus 文本。

Monitor 不再从 Orchestrator 拉取另一套统计，也不修改 Runtime 的路由权重。Runtime
事件是唯一事实来源，Monitor 只读、可重算、可审计。

## 4. 验收方式

```powershell
python -m pytest -q
python scripts\migrate_legacy_eval.py
python scripts\run_eval.py --limit 1
```

本阶段验收重点：

1. 旧场景可以被当前 schema 加载；
2. 工具名称经过显式映射；
3. Eval 读取当前 EventLog，而不是旧 trace；
4. Monitor 可以从同一 EventLog 重新生成 Trace 和指标；
5. 无法迁移的旧断言会显示为失败/跳过，不会静默通过；当前默认离线报告应为
   16/16，通过率 100%。
