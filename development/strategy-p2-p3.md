# P2/P3：Context 与 Memory 策略实验说明

## P2 Context

P2 只改变“长上下文如何投影给模型”，比较：

- `current_compactor`：当前 `RunContextCompactor`，使用一次有界 DeepSeek 摘要；
- `recent_message_truncate`：只保留最近消息尾部，不调用摘要模型；
- `structured_facts_plus_recent`：从原始输入提取预算、整租/合租、采光等结构化事实，再保留最近消息。

三臂使用同一条长输入、同一个房源 fixture、同一个质量 Rubric 和同一个 Runtime。输入中有大量无关历史噪声，结尾重复明确约束“预算 3500、整租、采光优先”，用来检查压缩后是否仍然完成推荐并遵守限制。

真实结果在 `data/eval/strategy/p2_context_deepseek.json`：

| arm | 质量通过 | 平均质量 | 输入 Token | 平均延迟 |
| --- | ---: | ---: | ---: | ---: |
| current_compactor | 3/3 | 1.0 | 13,770 | 30,324 ms |
| recent_message_truncate | 3/3 | 1.0 | 5,495 | 9,016 ms |
| structured_facts_plus_recent | 3/3 | 1.0 | 8,803 | 9,374 ms |

当前摘要臂有一次摘要回退，但最终任务质量仍通过；这个样本无法证明生产级替换，应在更多长对话和 holdout 上复验。因此 P2 不修改现有 Context 策略，只记录“当前摘要成本较高、摘要失败时有降级”的证据。

## P3 Memory

P3 比较跨会话是否真正改善任务，而不只验证写入：

1. 在会话 A 推荐房源；
2. 在会话 A 排除 B，并写入原因“离地铁太远”；
3. 在用户新会话 B 询问之前为什么不要 B；
4. 使用另一个 user_id 做隔离检查。

实验臂：

- `session_only`：不启用四层持久 Memory，作为无跨会话记忆基线；
- `full_four_layer_memory`：启用 Redis 工作记忆/摘要和 Chroma Profile/Episodic，使用 hash-v1 embedding、唯一 namespace 与集合名。

真实结果在 `data/eval/strategy/p3_memory_deepseek.json`：

| arm | 质量通过 | 平均质量 | 生命周期通过 | 隔离通过 | 输入 Token | 平均延迟 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| session_only | 0/3 | 0.6 | 0/3 | 3/3 | 23,778 | 35,312 ms |
| full_four_layer_memory | 3/3 | 1.0 | 3/3 | 3/3 | 38,701 | 40,930 ms |

这组结果支持保留四层 Memory：真实模型在新会话能召回排除原因，同时不泄漏给其他用户。代价是约 1 次额外模型调用量级的上下文和延迟，以及 Redis/Chroma 依赖；价格未配置，成本状态仍是 `not_configured`。该 tuning 结果不等于所有记忆类型都已证明有效，P7/P8 仍需用冻结 holdout 做最终复验。
