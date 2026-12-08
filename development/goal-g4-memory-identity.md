# G4：稳定房源身份与真实 Memory 生命周期

## 这一阶段解决什么问题

G1～G3 已经把场景契约、工具边界和领域路由固定下来，但还需要证明两件会直接
影响 Agent 可信度的事情：

1. 房源别名、稳定 `listing_id` 和排除决策不会因为下一轮推荐而漂移；
2. 运行结束后写入 Redis/Chroma 的四层 Memory，能被另一个会话按 `user_id` 召回，
   且不会泄漏给其他用户。

## 修改内容

- `src/rentalmind/evaluation/legacy.py`
  - 将旧 S03 的“隐式候选集 + A/B/C 映射”假设改成当前 Runtime 的真实契约：没有
    上下文时读取 `get_rental_listing_context`，返回 `listing_context_missing`，不虚构
    房源 ID。
  - 将 S04 固定为“推荐 → 保存排除决策 → 刷新推荐”的有序契约。
- `src/rentalmind/evaluation/assertions.py`
  - 排除验收同时读取推荐结果和成功的 `save_rental_listing_decision` 输出，以决策存储
    返回的稳定 `listing_id` 检查刷新结果。
  - 新增 `missing_listing_context` 断言，明确要求缺失上下文必须显式暴露。
- `src/rentalmind/memory/config.py`、`.env.example`
  - 将 Memory 读写默认超时从 2 秒调整为 10 秒。原因是远程 Chroma 使用 BGE
    Embedding 时，首次加载模型约 4.9 秒；2 秒会把合法冷启动误判为 Memory 后端失败。
    超时仍可由 `MEMORY_READ_TIMEOUT_SECONDS` 和 `MEMORY_WRITE_TIMEOUT_SECONDS` 覆盖。
- `docs/evaluation-contracts.md`
  - 记录 S03 的身份边界和 S04 的决策存储事实源，防止评测器重新引入隐式假设。

## 验收证据

```powershell
$env:PYTHONPATH='src'
python scripts/run_eval.py --memory-mode unit --output data/eval/g4_memory_identity_baseline.json
docker compose run --rm rentalmind-agent-py scripts/run_deepseek_eval.py `
  --memory-mode none `
  --scenario S03_alias_to_listing_id `
  --scenario S04_exclude_listing `
  --output data/eval/deepseek_g4_identity_20261026.json
docker compose run --rm rentalmind-agent-py scripts/run_eval.py `
  --memory-mode remote `
  --scenario S15_memory_lifecycle `
  --output data/eval/g4_s15_remote_20261026.json
```

结果：离线 30/30；真实 DeepSeek S03/S04 为 2/2；Docker Redis/Chroma 跨会话
S15 为 1/1。S15 曾因 2 秒读写超时导致 Chroma 首次 BGE 加载被取消，调整为 10 秒
后重新运行通过。远程报告保留在 `data/eval/g4_s15_remote_20261026.json/.md`。

## 非目标

本阶段没有实现房源候选的隐式恢复、并发 CAS、分布式租约或重新定义旧业务语义；
这些仍属于后续生产增强。评测契约只把当前 Runtime 真正能证明的边界写清楚。
