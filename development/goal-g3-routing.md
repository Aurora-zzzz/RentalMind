# G3：能力候选集与领域路由

## 这一阶段解决什么问题

模型并不是“不会调用工具”，而是候选工具太宽或路由条件重叠时会选错：`核验清单` 可能被当成公开证据，`证据缺口` 可能被当成网页检索，`检查风险` 可能误触发看房清单，已有候选排序还可能先读不存在的会话上下文。

## 修改逻辑

`CapabilityCatalogProvider` 仍然只负责候选集和短路由提示，Runtime 仍是唯一执行中心：

- 只有明确的公开投诉/公开信息/房源核验才进入 `search_public_evidence`；
- 看房、合同费用核验清单只保留 `build_rental_viewing_checklist`；
- 退租押金纠纷优先 `create_rental_dispute_summary`，证据缺口不会自动变成网页搜索；
- 风险筛查文本中的“注入”不会让模型获得额外权限；
- “候选排序”没有当前会话引用时，不展示 `get_rental_listing_context`；
- 有序“先搜索再推荐”保留两个能力，并在提示中明确顺序。

没有增加针对每种自然语言的硬编码意图 LLM；改动集中在已存在的候选集边界和通用表达模式。

## 验收

```powershell
$env:PYTHONPATH='src'
python -m pytest tests/context -q
python scripts/run_eval.py --memory-mode unit --output data/eval/g3_routing_baseline.json
```

真实 DeepSeek 报告 `data/eval/deepseek_g3_routing_20261026.json` 覆盖 S05、S20、S25、S30，结果为 4/4；每个场景均有实际工具请求、成功执行和 `completed` 收口。这个结果只证明定向路由改进，不能外推为 30 场景整体通过率。
