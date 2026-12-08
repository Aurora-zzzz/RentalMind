# G9：Context 与 Planning 的真实模型边界

## 目标

验证上下文压缩和复杂请求规划不是只在 Fake LLM 下成立：长上下文必须保留
预算、租住方式、关键偏好和明确排除项；多意图请求必须按依赖关系执行工具；
信息不足时必须先澄清，而不是使用默认参数调用房源工具。

## 本阶段修改

- `CapabilityCatalogProvider` 增加“推荐后审查合同”的有序能力链，并阻止未被用户
  明确请求的知识检索；识别“查/搜索/查询房源→推荐”的显式链路。
- Runtime 对缺少必要约束的房源调用执行前置拦截；合同审查在模型遗漏房源别名时，
  仅在同一请求存在成功推荐且请求显式指定 A/B/C 时补齐稳定 `listing_ref`。
- 评测轨迹只把实际执行的工具纳入 `actual_tools`，把策略拒绝、重复调用和预算拒绝
  保留在原始 `tool_results` 中，避免把“被阻止的调用”误判为真实执行。

## 离线验收

```powershell
python -m pytest -q
python scripts/run_eval.py --scenario S21_contract_after_recommendation `
  --scenario S26_independent_multi_intent `
  --scenario S27_contract_and_knowledge `
  --scenario S29_missing_information_clarification `
  --memory-mode unit --output data/eval/g9_planning_offline.json
```

结果：`169 passed, 3 skipped`；4 个规划场景 `4/4`，工具顺序、知识按需触发、
合同房源关联和缺失约束澄清均通过。完整报告见
`data/eval/g9_planning_offline.json/.md`。

## 真实 DeepSeek 验收

```powershell
docker compose run --rm rentalmind-agent-py scripts/run_deepseek_eval.py `
  --memory-mode none `
  --scenario S21_contract_after_recommendation `
  --scenario S26_independent_multi_intent `
  --scenario S27_contract_and_knowledge `
  --scenario S29_missing_information_clarification `
  --output data/eval/deepseek_g9_planning_final_20261026.json
```

结果：真实 `deepseek-v4-flash-0731` 为 `4/4` 通过；每个场景的模型请求、工具结果、
事件链、最终回答和 60 秒运行预算均保存在 JSON/Markdown 报告中。S21 的独立复测也
保存在 `data/eval/deepseek_g9_s21_final_20261026.json/.md`，S29 的独立复测保存在
`data/eval/deepseek_g9_s29_final_20261026.json/.md`。

## 与 Context Compaction 的关系

容器内真实 Context smoke 已验证一次有界压缩链路：
`data/eval/deepseek_context_smoke.json` 记录了真实摘要模型、输入/输出 Token、
`compaction_count=1` 及核心租房约束保留。G9 不把一次 smoke 扩大解释为无限上下文或
生产级摘要质量，而是用规划场景验证压缩后的任务边界仍能约束能力选择。

## 非目标与限制

- 不实现独立的并行调度器；多意图仍由 Runtime 的单一执行循环按能力依赖推进。
- 不宣称真实模型对所有开放中文表达都稳定理解；本阶段只覆盖列明的关键场景。
- 不把被 Policy 拒绝的工具调用从审计事件中删除；它们只不计入“实际执行轨迹”。
