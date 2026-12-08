# G2：工具 Schema、参数错误与有界修复

## 这一阶段解决什么问题

真实模型经常出现三类工具边界错误：把字符串传给对象字段、把不存在的字段传给工具、或者在工具失败后无限重复调用。G2 不替模型“猜答案”，而是把错误变成结构化消息，并由 Runtime 控制修复次数。

## 代码链条

1. `ToolRegistry` 找到工具后，`ToolExecutor.prepare()` 先做输入 Schema 校验。
2. 校验失败返回 `invalid_arguments`，并附带 `missing`、`unknown`、`type_errors`、`allowed_fields` 和 `repair_limit=1`。
3. Runtime 将该 `ToolResult` 作为正式 `tool` message 回写下一轮模型，模型最多有一次纠正机会。
4. 同一工具第二次仍然非法时，Runtime 写入第二次拒绝和 `BudgetExceeded`，Run 进入 `terminated`；之前成功的工具结果仍在 EventLog 和消息中。
5. 成功工具的相同规范化参数由 Runtime 去重；不同搜索参数不会仅按工具名被误判为重复。
6. 租房推荐工具的描述明确说明它接受约束，不接受搜索结果对象；结构化房源对象应交给比较工具。

## 初学者验收

```powershell
$env:PYTHONPATH='src'
python -m pytest tests/runtime/test_tool_errors.py tests/runtime/test_rental_recommendation_flow.py tests/tools -q
python scripts/run_eval.py --memory-mode unit --output data/eval/g2_tool_boundary_baseline.json
```

离线 30/30 只说明 Fake LLM 能走通约束链路；真实 DeepSeek 的 S09/S28 报告仍需单独查看。S28 当前已经实际请求了搜索→推荐，但第二次调用被 30 秒 Run deadline 拦截；这证明顺序路由正确，仍有真实运行时延迟/收口问题待后续 G7 处理。
