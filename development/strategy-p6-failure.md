# P6 Failure 降级策略对比

## 目标

验证外部证据或知识检索失败时，保留已经得到的确定性结果并显式说明限制，是否比收到失败后直接结束更有用且更安全。

## 实验臂

- `direct_stop`：评测专用模型适配器在第一条失败 Tool 结果后直接结束。
- `retain_partial_and_explain`：使用当前真实 DeepSeek Runtime 循环，让模型继续读取失败结果并生成降级回答。

Runtime、工具注册、故障注入、Provider、提示词和场景输入保持不变。P6 不修改生产 Runtime。

## 场景和指标

使用可重复注入的 S09 搜索失败、S14 RAG 无匹配和 S16 公开证据超时。S08 的同名证据归因和 S15 的跨会话生命周期分别在专门场景中审查，不与本实验混为同一故障臂。

记录有用结果保留、失败可见性、无依据结论、不确定性处理、任务质量、Token 和延迟。真实模型报告保留每次工具轨迹和错误。

```powershell
python scripts/run_failure_strategy_experiment.py --repetitions 3 --output data/eval/strategy/p6_failure_deepseek.json
```

只有在同一故障输入和冻结指标下确认问题后，才允许在 P7 修改一个主要策略因素。
