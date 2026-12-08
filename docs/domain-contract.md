# Domain Capability Contract

**状态：阶段 8C 已完成房源推荐、当前会话决策、四项辅助业务能力、知识 RAG 和证据边界能力。**

## 1. 目标

阶段 8A 把旧 RentalMind 的 M1 业务规则迁移到当前 Runtime，而不迁移旧项目的 Agent 编排循环：

```text
用户请求
  -> Runtime / Model
  -> recommend_rental_listings Tool
  -> 硬过滤 + 确定性评分
  -> 当前会话候选快照
  -> canonical Tool Result message
  -> 下一轮 Model
  -> save_rental_listing_decision Tool（可选）
```

Runtime 仍是唯一执行控制中心。领域服务不调用 LLM、不写 EventLog、不创建新的 Runtime。

## 2. 领域对象

| 对象 | 作用 | 不负责 |
|---|---|---|
| `RentalListing` | 规范化房源和来源边界 | 推荐排序、调用模型 |
| `ListingSearchRequest` | 描述明确硬过滤条件 | 解析用户意图、写会话状态 |
| `ListingRecommendationRequest` | 描述预算、户型、区域和偏好 | 决定是否调用 Tool |
| `RecommendationCandidate` | 保存房源、分数、理由、权衡和缺失字段 | 修改 Runtime 状态 |
| `ListingRecommendationResult` | 稳定的推荐输出 | 生成自然语言回答 |
| `ListingDecisionState` | 当前用户+会话的候选、收藏、排除、选择 | 长期用户画像、跨会话记忆 |
| `ListingRepository` | 提供规范化房源数据 | 调用 LLM、联网核验 |

`RentalListing` 中的 `source_type/is_live/demo_only` 必须明确；当前数据是固定演示数据，不代表实时库存。

默认 fixture 是 `data/demo/listings.json`。旧 RentalMindAgent 的 24 条演示数据原样保存在 `data/demo/rentalmind_demo_listings_v1.json`，可通过 `RENTALMIND_LISTINGS_PATH` 显式选择。该旧 fixture 保留了原始字段缺失情况（例如城市和地铁信息可能为空），不能与当前默认 fixture 的搜索能力假设混为一谈，也不代表实时库存。

另外，`D:/LLM/RentalMind/data/validation/rental_real_schema_v1.json` 已转换为 `data/demo/rental_real_schema_v1_normalized.json`。该文件包含 270 条非实时 validation 样本，适合扩大搜索、推荐和排序演示。转换只把数据集范围内可解释的缺失城市补为“上海”，并在 `normalization.city_method` 中标记为推断；空的地铁和标签字段保持为空。重复 `listing_id` 使用稳定的 `-dup-NN` 后缀，原 ID 保留在 `original_listing_id`。

## 3. 推荐规则

`RentalListingRecommendationService` 按以下顺序工作：

1. 使用预算、城市、区域、户型、整租/合租、面积执行硬过滤；
2. 对命中候选计算确定性维度分数；
3. 不可用维度保持 `None`，不进入评分分母；
4. 按总分、可评分维度数、租金、`listing_id` 做稳定排序；
5. 返回理由、trade-off、缺失字段和数据免责声明；
6. 给当前推荐结果分配稳定的 A/B/C 引用。

当前阶段只有预算匹配和朝向代理可评分；风险、通勤和灵活性显式不可用，不由模型补造。

## 4. 当前案件状态与长期 Memory 的边界

`InMemoryListingDecisionStore` 只按 `user_id + session_id` 隔离，保存：

- 最近一次推荐候选快照；
- 收藏房源 ID；
- 排除房源及理由；
- 当前选中房源；
- 决策日志。

它不是四层 Memory 的替代品，也不写入用户画像或情景记忆。阶段 8C 增加了 `RedisListingDecisionStore`，只改变存储实现，不改变 Tool 契约。

`save_rental_listing_decision` 只能把 A/B/C 解析为当前会话最近一次推荐中的稳定 `listing_id`，不会跨会话猜测引用。

## 5. Tool 与 Workflow 边界

### `search_rental_listings`

只读硬过滤和稳定排序，不负责最终推荐解释。

### `recommend_rental_listings`

调用确定性推荐服务并写入当前会话候选快照。它不调用模型、不联网、不写长期 Memory。

### `save_rental_listing_decision`

保存 `favorite`、`exclude`、`select`、`remove_favorite`、`undo_exclude` 或 `clear_selection`。未知 A/B/C 或不存在候选时返回结构化失败。

### `get_rental_listing_context`

读取当前会话候选和显式决策，不发起新的搜索。

### `compare_rental_listings`

可以接收当前会话的 `listing_refs`（例如 A/B），也可以接收用户提供的结构化 `listings`。它只按已知月度成本和可用通勤数据做保守排序，缺失字段必须显式返回。

### `check_rental_listing_risk`

只扫描用户提供的房源文字，输出可解释的高/中/低风险信号和核验动作。不访问网页，不判断产权，也不作法律结论。

### `build_rental_viewing_checklist`

根据通用、风险、签约或通勤关注点生成清单。它是行动建议，不声称已经看房或完成核验。

### `review_rental_contract`

它是一个纯领域 `ContractReviewWorkflow` 的 Tool 适配器：解析合同字段、检查常见条款，并可与当前会话选中的房源月租比较。Workflow 不调用 LLM、不创建循环、不写 EventLog、不保存合同全文；Runtime 仍负责调用、预算、结果回写和下一轮模型。

所有 Tool 仍经过 Registry、参数校验、Policy、预算、超时、事件记录和 canonical Tool Result message。

### `search_rental_knowledge`

按需检索独立的 `rentalmindpy_knowledge_v1` 知识 collection，返回带来源和 citation 的片段。它不查询 Profile/Episodic Memory，不访问实时房源，也不作法律结论。

### `search_public_evidence` 与 `build_listing_verification_report`

前者调用可注入的公开搜索 Provider，后者用 `ListingVerificationWorkflow` 对目标房源和候选证据做确定性关联。搜索失败、同名小区和弱关联必须显式保留，不能输出已验证房源的结论。

### `create_rental_dispute_summary`

生成事实时间线、证据和证据缺口，不创建工单、不联系第三方、不作法律判断。

## 6. 非目标

阶段 8A/8B/8C 不实现：实时房源 API、真实公开网页 Provider、生产级知识运营、并行 Workflow、第二个 Agent Loop 或多 Agent 编排。合同审查和纠纷摘要结果不替代正式法律意见。
