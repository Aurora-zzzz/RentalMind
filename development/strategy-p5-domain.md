# P5 Domain 策略对比

## 目标

验证租房领域的“硬约束过滤 + 软偏好排序”是否比一个可解释的简单基线更符合冻结的业务参考规则。

## 实验设计

- `rent_ascending_baseline`：先执行相同硬约束过滤，再按月租升序。
- `current_domain_strategy`：使用现有 `RentalListingRecommendationService`，将预算匹配和采光代理作为可用维度排序。
- 固定房源数据：`data/demo/rental_real_schema_v1_normalized.json`。
- 固定案例：`data/eval/strategy/p5_domain_cases_v1.json`。
- 参考规则由人工预先写入案例，不在运行时从当前策略生成。

## 指标

硬约束违反率、Top-3 交集质量、排序位置一致性、采光偏好满足率，以及未知字段误补全率。该实验直接测量领域服务，不把它包装成自然语言回答质量。

## 运行

```powershell
python scripts/run_domain_strategy_experiment.py --output data/eval/strategy/p5_domain_comparison.json
```

通过条件是：两臂都不违反硬约束，当前策略相对基线在参考排序上的质量不退化；如果不满足，只记录证据并进入 P7 的单因素修改分析，不直接改业务规则。
