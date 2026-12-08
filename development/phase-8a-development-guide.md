# 阶段 8A 开发说明：房源推荐与当前决策闭环

## 1. 这一阶段解决什么问题

阶段 7 已经有 Runtime、领域意图和 Plan，但实际业务 Tool 只有房源搜索。用户说“按预算推荐几套，并选择 A”时，系统还不能完成完整业务链路。

阶段 8A 迁移旧 RentalMind 中最稳定的 M1 业务：

```text
规范化房源
  -> 硬过滤
  -> 确定性评分和排序
  -> 返回 A/B/C 候选
  -> 保存当前会话决策
```

这里没有把旧项目的 AgentOrchestrator 搬过来。模型仍负责决定是否调用哪个 Tool，Runtime 负责执行和继续循环，领域代码只负责业务事实和规则。

## 2. 每个文件在链条中的作用

### `src/rentalmind/domain/rental/models.py`

放规范化房源、搜索请求和推荐请求。它把旧数据中的 `rent_monthly/area_m2` 等概念统一成当前项目的 `monthly_rent/area_sqm`，并显式保存 `source_type/is_live/demo_only`。

### `src/rentalmind/domain/rental/in_memory.py`

提供固定演示房源的只读仓储。它只做硬过滤，不做模型判断，不保存用户选择。

### `src/rentalmind/domain/rental/recommendation.py`

迁移旧 `listing_decision_workflow.py` 的确定性规则：预算过滤、评分、稳定排序、理由、权衡和缺失字段。不可用的通勤、风险等维度保持为空，不由模型补造。

### `src/rentalmind/domain/rental/decision.py`

保存当前 `user_id + session_id` 的候选快照、收藏、排除、选择和决策日志。它不是长期 Memory，不写用户画像，也不跨会话猜测 A/B/C。

### `src/rentalmind/capabilities/rental.py`

把领域服务包装成 Runtime 可发现的 Tool：

- `recommend_rental_listings`：推荐并保存候选快照；
- `save_rental_listing_decision`：保存显式的 favorite/exclude/select 等动作；
- `get_rental_listing_context`：读取当前会话候选和决策。

这些 Tool 不启动循环，所有调用仍经过 Registry、参数校验、Policy、预算和事件记录。

### `src/rentalmind/tools/spec.py` 与 `tools/executor.py`

把 `user_id` 和 `session_id` 传给 Tool。这样 Tool 可以正确隔离当前案件状态，同时不让 Tool 直接读取 RunState。

### `src/rentalmind/app/bootstrap.py`

在一个 Runtime 图中注册搜索、推荐、决策保存和决策读取四个能力，并创建默认的进程内 Decision Store。

### `src/rentalmind/planning/compiler.py`

把 `recommend_listings` 领域意图映射到真实的 `recommend_rental_listings` Tool。`compare_listings` 暂时保留搜索候选，等待阶段 8B 的比较 Tool。

## 3. 为什么评分仍然由代码完成

模型可以理解用户偏好并生成自然语言，但不能自行：

- 修改租金；
- 编造缺失的朝向或通勤时间；
- 自行改变候选排序；
- 把演示房源描述成实时库存。

因此阶段 8A 的评分是确定性的，模型只解释结果。

## 4. 验收方式

```powershell
$env:PYTHONPATH='.;src'
python -m pytest -q
```

关键验收包括：

1. 硬过滤后推荐结果稳定；
2. 推荐结果有 A/B/C 别名；
3. 不可用维度不会进入评分分母；
4. 不同用户或会话之间不会共享候选；
5. Runtime 能先调用推荐，再调用保存决策；
6. A/B/C 只能解析当前会话最近一次推荐结果；
7. 工具结果会以 canonical Tool message 返回下一轮模型；
8. 既有 Runtime、Memory 和规划测试继续通过。

## 5. 本阶段没有做什么

本阶段没有接入实时房源、数据库、Redis Decision Store、公开网页核验、房源比较、风险检查、合同审查或多 Agent。这些属于后续阶段，避免一次迁移过多旧项目耦合。
