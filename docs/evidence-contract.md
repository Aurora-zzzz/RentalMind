# Public Evidence and Verification Contract

**状态：阶段 8C 已加入公开证据搜索接口和确定性关联 Workflow。**

## 1. 两步模型

公开证据处理分为两个能力：

1. `search_public_evidence`：通过可注入 Provider 获取公开网页候选证据；
2. `build_listing_verification_report`：根据目标房源事实和候选证据建立确定性关联报告。

搜索 Provider 可以失败、超时或暂未配置。证据报告不能绕过这些状态。

## 2. 关联等级

报告使用以下关联等级：

- `exact_listing_id`；
- `exact_source_url`；
- `exact_address`；
- `same_community_only`；
- `unrelated`。

只有前三种属于目标房源的稳定候选关联；同名小区、相似标题和模糊关键词不能被描述为已核验事实。

## 3. 输出边界

报告必须保留：

- 搜索状态；
- 搜索次数；
- URL、标题、摘要和来源站点；
- 关联等级及理由；
- `listing_verified=false`；
- “不代表产权、真实性或投诉事实已成立”的限制说明。

搜索失败时仍可保留此前已经完成的推荐、比较或合同分析。证据 Workflow 不调用 LLM、不访问数据库、不创建第二个 Runtime。
