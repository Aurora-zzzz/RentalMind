# 阶段 8B 开发说明：比较、风险、看房清单与合同审查

## 1. 这一阶段解决什么问题

阶段 8A 已能推荐房源并保存 A/B/C 决策。阶段 8B 补齐四个面试中最容易展示的租房业务能力，但仍保持一个 Runtime：

```text
模型选择能力
  -> Registry / 参数校验 / Policy
  -> 一次确定性 Tool 或受约束 Workflow
  -> Tool Result message
  -> Runtime 决定继续、询问或结束
```

没有新增 Agent、没有新增消息循环，也没有让业务代码直接修改 RunState。

## 2. 四项能力的职责

### 房源比较：`compare_rental_listings`

支持两种输入：

1. `listing_refs`：当前会话中已经推荐的 A/B/C；
2. `listings`：用户提供的结构化房源对象。

服务会规范化租金、费用、押金、通勤时间、面积和户型，按已知月度成本做保守排序，并把缺失字段返回给模型。它不会因为缺少押金或通勤数据而假装可以完整比较。

### 风险检查：`check_rental_listing_risk`

只检查用户提供的 `listing_text`。规则输出结构化信号、严重程度和下一步核验动作。它不访问网页，不判断产权，不输出法律结论。

### 看房清单：`build_rental_viewing_checklist`

先返回通用清单，再根据“风险、合同、通勤”等 focus 增加专门章节。输出中明确 `inspection_completed=false`，避免把建议清单误解成已完成的房屋检查。

### 合同审查：`review_rental_contract`

这是 `ContractReviewWorkflow` 的统一 Tool 适配器。Workflow 负责：

1. 从纯文本提取租金、押金、付款周期和租期；
2. 标记缺失值和歧义值；
3. 检查提前退租、维修责任等常见条款；
4. 在存在当前候选时比较合同月租和房源月租；
5. 返回知识查询建议和限制说明。

Workflow 不调用 LLM、不调用网络、不保存合同全文、不创建第二个 Runtime。没有提供房源引用时，仍可完成合同条款审查，但不会猜测比较对象。

## 3. 文件职责

- `src/rentalmind/domain/rental/comparison.py`：房源字段规范化和保守排序；
- `src/rentalmind/domain/rental/risk.py`：风险信号规则；
- `src/rentalmind/domain/rental/viewing.py`：分阶段看房清单；
- `src/rentalmind/domain/rental/contract_review.py`：纯合同审查 Workflow；
- `src/rentalmind/capabilities/rental.py`：把四项能力接入统一 Tool 契约；
- `src/rentalmind/app/bootstrap.py`：在单一 Runtime 注册能力；
- `src/rentalmind/understanding/domain_understanding.py`：识别风险、看房清单和合同审查领域意图；
- `src/rentalmind/planning/compiler.py`：把领域意图映射到真实能力名称。

## 4. 验收

```powershell
$env:PYTHONPATH='.;src'
python -m pytest -q
```

必须覆盖：

- 比较完整数据和缺失字段；
- A/B/C 只能从当前会话解析；
- 风险高信号优先级；
- 看房 focus 的增量章节；
- 合同字段提取、歧义和月租冲突；
- 合同文本超长或房源引用未知；
- 四项能力均能经 Runtime 返回下一轮模型；
- 旧阶段 Runtime、Memory 和推荐测试继续通过。
