# P4：RAG 检索与回答质量实验

## 做法

P4 对同一组 3 个问题做两个臂：

- `rag_off`：只禁用 `search_rental_knowledge` 的注册可用性，其他工具、模型、Runtime 和输入不变；
- `current_rag`：使用当前 Hash/`rental-v1` 知识库 Tool，返回带 citation 的片段。

每臂 3 次重复，共 18 条真实 DeepSeek 运行。专门的 `rag_checks` 与通用任务质量分开：检索命中、引用支持和最终回答不能混为一个数字。

## 结果

来自 `data/eval/strategy/p4_rag_deepseek.json`：

| arm | 质量通过 | 平均质量 | RAG 证据支持 | 不确定性处理 | 输入 Token | 平均延迟 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `rag_off` | 5/9 | 0.8889 | 0/9 | 9/9 | 14,275 | 12,809 ms |
| `current_rag` | 9/9 | 1.0000 | 9/9 | 9/9 | 12,225 | 8,751 ms |

RAG-off 有一条合同工具参数修复耗尽的失败样本，保留在报告中；即使回答流畅，也不计为有证据支持。当前 RAG 在这组问题上同时提高了证据可支持性和最终回答质量，暂不修改检索实现，保留当前策略并在 holdout 复验。

## 边界

样本只有 3 类查询，不能宣称 RAG 对所有租房问题都有效；知识库命中率仍需与回答层分开观察，`cost_status` 仍为 `not_configured`。
