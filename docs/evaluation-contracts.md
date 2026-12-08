# 评测场景契约与 G1 证据

## 目的

评测不能只比较一条固定的工具列表。真实模型可能在不改变业务目标的前提下调用一个只读上下文工具，也可能因为参数修正产生一次被拒绝调用。因此每个场景同时保留历史轨迹和可解释的执行契约。

`Scenario.expected_tools` 保留迁移前的精确轨迹，用于历史对照；`execution_contract` 是当前 Runtime 的验收边界：

- `required_tools`：必须至少执行的能力；
- `allowed_optional_tools`：允许但不强制的只读或交接能力；
- `forbidden_tools`：出现即失败的能力；
- `ordering_constraints`：依赖关系的先后约束；
- `max_attempts`：一次场景允许保留在原始工具结果轨迹中的最大尝试数；
- `max_redundant_calls`：同一工具重复出现的最大冗余数；
- `expected_terminal_state`：场景收口状态；
- `fault_injection`：确定性故障的注入层、模式和匹配范围。

### 当前身份边界

S03 不再假设评测 Fixture 中存在一个未由 Runtime 产生的 A/B/C 候选批次。当前
Runtime 没有候选上下文时，会调用 `get_rental_listing_context` 并返回
`listing_context_missing`，然后要求用户提供有效的房源引用；它不会凭空把别名映射
成房源 ID。S03 的解析契约因此验证这个显式边界，而不是把旧场景对隐式候选集的假设
冒充为稳定 ID 能力。

S04 的排除验收以决策存储返回的稳定 `listing_id` 为事实源。刷新推荐结果可以不重复
返回 `excluded` 字段，但被排除的稳定 ID 不能重新出现在活动推荐中。

当前 30 个场景由 `normalize_legacy_scenario()` 解析为 `resolved-v1` 契约。默认上限与 Runtime 的有界策略一致：8 次工具尝试、1 次冗余调用、最终状态 `completed`。如果某个场景需要更紧的边界，应在该场景中显式覆盖，不能依赖隐藏的评测默认值。

## 故障注入

故障注入由场景契约传给评测 Fixture，不再依赖模型把 `S09`、`S16` 等编号回写到查询字符串：

- S09：公开证据 Provider 返回可见的 timeout 失败；推荐结果应保留；
- S14：RAG Tool 在实际被调用时返回 `knowledge_status=no_match`，并标记 `fault_injected=true`；
- S16：公开证据 Provider 抛出 timeout，由 ToolExecutor 统一归类。

离线 Runner 的 S14 报告已证明合同结果保留、RAG 失败可见且未伪造知识库引用。真实 DeepSeek 的 S14 复测没有调用 RAG，因此注入没有发生；这被记录为模型工具选择问题，留给 G3/G6 处理，不能被评测器修正掩盖。

## 统计口径

`EvaluationReport.execution_statistics` 从每个场景的原始 `requested_tool_names`、`tool_results` 和 EventLog 投影以下计数：

- `model_requests` / `model_calls_completed`：模型轮次开始与模型调用完成；
- `tool_requests`：模型请求的工具调用数；
- `tool_executed` / `tool_successes`：进入执行边界及成功返回的调用；
- `parameter_validation_rejections`：Schema 参数校验拒绝；
- `tool_execution_failures`：工具执行异常；
- `provider_failures`：工具返回 `success=false`；
- `corrected_successes`：失败后同一能力随后成功；
- `duplicate_rejections`：Runtime 去重策略拒绝；
- `timeouts` / `budget_rejections`：超时和预算边界事件。

统计不会把 `actual_tools` 的压缩业务轨迹当作原始调用数，也不会把 Fake LLM 结果写入真实模型报告。

## G1 验收证据

```powershell
$env:PYTHONPATH='src'
python scripts/audit_eval_contracts.py
python scripts/classify_eval_failures.py data/eval/deepseek_g0_20261026.json
python -m pytest tests/evaluation tests/tools -q
python scripts/run_eval.py --memory-mode unit --output data/eval/g1_contract_baseline.json
```

产物：

- `data/eval/scenario_contract_audit.json/.md`：30 个唯一场景的解析后契约；
- `data/eval/g0_failure_classification.json`：基线失败的保守分类；
- `data/eval/g1_contract_baseline.json/.md`：离线契约与统计基线；
- `data/eval/deepseek_g1_faults_20261026.json/.md`：3 个故障场景的真实 DeepSeek 复测；
- `data/eval/deepseek_g1_s14_20261026.json/.md`：S14 单场景复测。

G1 只证明评测契约、Fixture 和统计口径可信，不代表真实 DeepSeek 的工具选择已经达到目标通过率。
