# G7：韧性、预算与部分结果收口

## 目标

让外部工具超时、提供方失败、模型协议错误和非法参数不会把 Runtime 变成
无限重试循环，也不会丢掉已经成功得到的结果。失败必须进入统一的 ToolResult、
消息和 EventLog；当存在明确的能力顺序时，Runtime 可以执行一次有界恢复，
否则应诚实地结束为未知/部分结果。

## 本阶段修改

- `src/rentalmind/tools/spec.py`
  - 错误 ToolResult 的结构化 `output` 也进入下一轮模型消息，保留失败原因、
    部分结果和未知状态。
- `src/rentalmind/tools/executor.py`
  - `search_public_evidence` 的上游 `success=false`、`failed/timeout` 结果统一
    为不可重试的 `provider_failure`，但不丢弃原始失败载荷。
- `src/rentalmind/context/providers/capabilities.py`
  - 下一轮候选能力会排除不可重试失败的工具；搜索→推荐、合同→知识检索继续
    由 `required_capabilities` 声明顺序，Runtime 仍拥有唯一执行循环。
- `src/rentalmind/runtime/loop.py`
  - 同一模型轮次在不可重试提供方失败后停止兄弟调用。
  - 对证据报告增加执行时依赖边界：搜索失败后，只有带完整失败/未知字段的
    有意降级报告可以执行；陈旧或不完整调用在工具边界前被拒绝。
  - 对公开证据/知识检索的不可重试提供方失败增加跨轮阻断，避免模型重复搜索。
  - 在已完成前置搜索、明确声明下一能力且模型出现一次协议错误时，允许一次
    可审计的 Runtime 恢复调用；仍受 `max_iterations`、`max_tool_calls` 和总超时
    限制，不会递归重试。
  - 推荐参数连续修复失败时，若搜索结果已成功保留，则完成为带免责声明的
    部分结果，而不是把搜索结果丢弃或声称已完成推荐。
- `src/rentalmind/domain/rental/models.py`、`src/rentalmind/capabilities/rental.py`
  - 在推荐 Tool 边界接受有界的模型字段别名（`max_budget`、`orientation`、单个
    字符串 preference），并归一化为领域请求模型；不改变内部规范字段。
- `src/rentalmind/evaluation/runner.py`、`scripts/run_deepseek_eval.py`
  - 真实评测支持显式 `RunLimits` 注入；DeepSeek 评测使用有限的 60 秒总运行预算，
    不修改生产 API 默认预算。

## 验收证据

离线故障场景：

```powershell
python scripts/run_eval.py --scenario S09_search_failure_partial `
  --scenario S16_timeout_degradation --scenario S28_search_then_recommend `
  --output data/eval/g7_faults_final_offline_v2.json
```

结果为 3/3，覆盖部分结果保留、失败/超时分类、重复失败阻断和搜索→推荐顺序。

真实 DeepSeek：

```powershell
docker compose run --rm rentalmind-agent-py scripts/run_deepseek_eval.py `
  --memory-mode none --scenario S09_search_failure_partial `
  --scenario S16_timeout_degradation --scenario S28_search_then_recommend `
  --output data/eval/deepseek_g7_faults_final_20261026.json
```

最终报告为 3/3（100%），模型、工具轨迹、失败载荷和终止状态均保存在 JSON/Markdown
报告中；此前的失败报告 `deepseek_g7_faults_20261026.*`、`deepseek_g7_faults_final_v2/v3/v4/v5.*`
保留，证明没有用新报告覆盖失败证据。

定向回归：相关 Runtime、评测、领域和工具测试 82/82 通过。

## 非目标

本阶段没有承诺 exactly-once、无限自动重试或多副本全局调度；60 秒只是真实评测
预算，不等于把生产 API 请求超时无限延长。模型仍可能在未声明的复杂请求上选择不理想
的能力，Runtime 只保证统一边界、预算和诚实降级。
