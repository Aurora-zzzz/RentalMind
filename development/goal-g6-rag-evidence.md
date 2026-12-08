# G6：RAG 触发、证据交接与失败降级

## 目标

RAG 只在用户明确要求一般规则、政策或解释时触发；合同审查必须先产生结构化
结果，再把该结果和用户请求交给知识检索。检索失败时，已有合同事实必须保留，
最终回答不能把未命中的知识写成已核验结论。

## 本阶段修改

- `src/rentalmind/context/providers/capabilities.py`
  - 将“提前退租扣两个月押金”从纠纷路由中排除；只有明确的纠纷、争议、不退押金、
    退押金失败等表达才进入 `create_rental_dispute_summary`。
  - 将“解释退租规则”等表达识别为显式知识请求，不再只匹配“解释一般规则”。
  - 为合同事实 + 一般规则请求声明有界顺序：
    `review_rental_contract → search_rental_knowledge`。
- `src/rentalmind/context/models.py`、`assembler.py`
  - `ContextSnapshot` 携带当前尚未完成的 `required_capabilities`，不保存业务事实，
    只向 Provider 暴露能力顺序。
- `src/rentalmind/llm/serialization.py`
  - 当存在明确的待执行能力时，为 Anthropic-compatible Provider 发送一个命名
    `tool_choice`；每轮只强制当前第一步，下一轮由 Runtime 根据成功工具结果推进。
  - Runtime 仍是唯一循环、预算、工具执行和错误收口中心，Provider 不拥有执行循环。
- `data/eval/agent_scenarios_v1.json`
  - S27 补齐合同事实文本。原场景要求“合同事实结果”和 RAG，但输入没有合同文本，
    与断言不一致；S12 已覆盖“没有合同文本”的澄清边界。
- 新增上下文和序列化测试，验证纠纷路由、候选集合和命名工具选择。

## 验收证据

```powershell
$env:PYTHONPATH='src'
python -m pytest tests/context/test_provider_assembly.py tests/llm/test_serialization.py -q
python scripts/run_eval.py --memory-mode unit `
  --scenario S13_contract_rag_on_demand --scenario S14_rag_failure_partial `
  --scenario S27_contract_and_knowledge --output data/eval/g6_routing_baseline.json
docker compose run --rm rentalmind-agent-py scripts/run_deepseek_eval.py `
  --memory-mode none --scenario S13_contract_rag_on_demand `
  --scenario S14_rag_failure_partial --scenario S27_contract_and_knowledge `
  --output data/eval/deepseek_g6_rag_final_20261026.json
```

结果：上下文/序列化测试 9/9，离线 3/3，统一真实 DeepSeek 报告 3/3。S14 的
RAG 故障由评测 Fixture 实际注入，合同结果仍保留，回答没有伪造知识库依据。
修复前的失败报告 `data/eval/deepseek_g6_rag_20261026.json` 仍保留，证明本次
通过不是覆盖旧报告或扩大 N/A 的结果。

## 非目标

本阶段没有把所有合同请求无条件送入 RAG，没有实现实时政策源，也没有把模型自由
回答改写成业务结论。RAG 的引用、时效未知和外部源不可用仍按现有知识库契约表达。
