# 主 Goal 验收台账（2026-10-26）

本文档只记录已经实际运行过的证据，不把“代码存在”直接写成通过。状态含义：

- `PASS`：交付物、命令和必要断言全部满足；
- `PARTIAL`：部分能力已验证，但仍有主 Goal 要求未满足；
- `FAIL`：已运行验收且必要条件不满足；
- `NOT RUN`：尚未执行；
- `BLOCKED`：缺少外部资源或人工决策，不能安全推进。

## 当前 Gate

| Gate | 状态 | 证据 | 未满足项 |
|---|---|---|---|
| E0 仓库审查与基线 | PASS | `pytest -q`；`scripts/run_eval.py --memory-mode unit`；Docker 状态检查；Git commit `147d4f9` 冻结原始进展 | 尚未配置远程推送；不把本地 commit 当作远程备份 |
| E1 DeepSeek 最小基线 | PASS | `scripts/run_deepseek.py` 返回 `API_OK`；`run_rental_demo.py --mode deepseek` 完成；Docker `/v1/chat` 真实完成请求 | 真实多场景基线仍需单独解读，不能用一次调用代表整体质量 |
| E2 Observability | PASS（当前范围） | 当前宿主机回归 `169 passed, 3 skipped`；此前 Docker 集成回归 `153 passed, 1 skipped`；`/metrics` 已出现 DeepSeek provider、Token、失败/终止和成本配置状态；HTTP trace/status 资源归属检查已验证；Context 摘要模型 usage 也进入 compaction 事件和指标 | 成本单价未配置时保留 `unavailable`；多副本和外部认证不在本轮范围 |
| E3 真实模型评测 | PASS（评测平台与固定场景质量范围） | 30 个中文场景；Fake 全量 30/30；最终真实报告 `data/eval/deepseek_g10_full_20261026.json` 为 27/30（90.0%），失败轨迹保留；8 个重点场景各重复 3 次为 24/24 | 真实模型仍可能在开放输入上选择不稳定；该 Gate 不把固定集通过率解释为开放域可靠性，模型失败轨迹和 Runtime 边界均保留 |
| E4 Context/Compaction | PASS | compaction 单元/集成测试通过；容器内真实 DeepSeek smoke 已完成（`data/eval/deepseek_context_smoke.json`：`status=completed`、`compaction_count=1`、`compaction_failed_count=0`），摘要保留预算 3500、整租、采光和不补充地址/产权等关键约束，并记录 input/output usage 和 provider metadata；单条超大用户消息会进入摘要投影而不重复发送原文 | 当前 smoke 只证明一次有界压缩链路，不能据此宣称无限上下文或生产级摘要质量 |
| E5 Understanding/Planning | PASS | 规则理解、Plan 校验和 Runtime 测试通过；`data/eval/planning_ab_report.json` 对 29 个非 Memory 场景完成“复杂度门 vs 始终规划”对照，两臂工具轨迹均 29/29 一致；复杂度门理解调用 5 次，对照臂 30 次 | 该实验使用 Fake LLM，真实模型规划质量仍归 E3 观察 |
| E6 Tool/Policy/MCP | PASS（Tool 与 MCP 边界范围） | Registry、Policy、MCP 基础测试通过；`ToolExecutor` 在统一边界执行输入/输出 Schema 和最大输出字节校验（`output_too_large`）；MCP 输出带 `trust=untrusted` 元数据并进入模型消息；重复/非法/越权调用均有事件 | 完整 MCP Resources/Prompts/Tasks 生命周期属于明确非目标；MCP 仍是可选外部能力，不宣称完整协议覆盖 |
| E7 领域可信度 | PASS | 领域单测、16 个离线场景和真实租房请求通过；演示数据边界明确 | 无实时库存与公共证据 Provider，不属于本轮阻塞 |
| E8 RAG/Evidence | PASS | `scripts/run_rag_benchmark.py`：5 个独立查询，Hit@1=0.8、Recall@k=1.0、无匹配识别率=1.0；引用 ID 可追溯；缺失 `effective_date` 明确记为 unknown | 真实外部政策源的新鲜度仍不在本地 Fixture 范围 |
| E9 Memory 生命周期 | PASS（四层生命周期范围） | 容器验收 `s15_remote_memory=PASS`；Redis/Chroma 集成通过；精确会话/用户删除、匿名拒绝、Profile 精确纠正、PII 脱敏和 Redis `source_event_id` 幂等追加均有测试；LLM 只产生候选，Profile 合并受规则约束 | 并发 CAS、完整 PII 策略和旧数据辅助索引迁移属于后续生产增强，不能据此宣称完整治理 |
| E10 Resilience/Budget | PASS（单 API 副本范围） | 预算、超时、工具失败、取消边界和容器恢复通过；Redis RunLock 已实现 compare-token 续租心跳并有单测；request claim 具备 owner token/CAS | 不宣称 exactly-once；多副本租约争用和完整自动重试恢复属于非生产范围 |
| E11 API/并发/持久化 | PASS（单 API 副本范围） | `/health/ready` 三依赖 ok；Docker 默认使用 Redis EventLog、Snapshot、ActiveRun、RunLock 和 IdempotencyStore；真实 Redis-backed HTTP 并发 `request_id` 一条 `200 completed`、一条 `409 request_in_progress`；status/trace 缺少身份返回 400、错误身份返回 403、正确身份返回 200；API 重启后同一 Run 的 status/trace 可从 Redis 恢复；启动时会重建 WAITING_USER active index；Redis/内存 claim 及 CAS 完成均有测试 | 没有真实用户认证；未知副作用的 RUNNING Run 不自动重放；Worker 崩溃时 PENDING 只能依靠 TTL 回收；不宣称多 API 副本生产级一致性 |
| E12 最终回归与面试包 | PASS（已完成范围） | 当前回归 `169 passed, 3 skipped`；Docker 集成历史证据 `153 passed, 1 skipped`；离线评测 30/30；真实 DeepSeek 全量 27/30、稳定性 24/24；A/B、Context smoke、G10 报告和面试文档均已保存 | E2/E3/E6/E9/E10 的生产级或真实开放输入限制仍按上表保留，不因最终回归通过而隐藏 |

## 已确认的运行结果

- 宿主机确定性回归：当前 `169 passed, 3 skipped`；设置
  `RENTALMIND_RUN_INTEGRATION=1` 后为 `153 passed, 1 skipped`；唯一跳过项是
  `tests/api/test_main.py` 的宿主环境 FastAPI 缺失，容器 HTTP 合约已通过。
- 离线评测：30/30，Fake LLM 与确定性工具链路，`pass_rate=1.0`；其中保留旧迁移核心 16 个场景，新增 14 个当前 Runtime 场景。
- 真实 DeepSeek 全量评测：最终 `data/eval/deepseek_g10_full_20261026.json` 为 30 个场景、`27/30` 通过（90.0%）；报告与 Fake 基线严格分离，失败场景保留模型轨迹和 Runtime 事件，不能解读为 API 可用率。
- 真实 Context smoke：Run `bfcf6a1b-ce1e-4130-b8d8-5a824739fd65` 在容器网络中记录了真实摘要调用（provider、模型、输入/输出 Token `7638/600`）和 `ContextCompactionCompleted`，摘要保留核心租房约束，并以 `status=completed`、`passed=true` 收口；这只证明一次有界压缩链路，不代表无限上下文能力。
- 最新路由回归：当前源码容器中 S24 同名证据边界、S26 风险+看房双意图、S28 搜索→推荐均实际通过，报告为 `data/eval/deepseek_focus_final.json`。
- 规划对照实验：复杂度门臂 `understanding_runs=5`，始终规划臂 `understanding_runs=30`；两臂工具轨迹均 `29/29` 匹配，最新平均延迟分别为 `17.779ms` 与 `18.707ms`（本机离线测量）；真实 Token 成本在 Fake 实验中标记为 unavailable。
- 前后对照：`data/eval/before_after_report.json` / `.md` 对比历史 16 场景与当前 30 场景；共享场景通过率保持 `16/16`，平均延迟从 `20.222ms` 变为 `19.068ms`；两份 Fake 报告的 Token/成本均诚实标记 unavailable，真实成本以 DeepSeek 报告的 `not_configured` 保留。
- 最新容器权威验收（build `source-b2ef8c5de4a285fb`）：`http_contract=PASS`、`stage 5D memory integration: PASS`、
  `stage 5E semantic memory integration: PASS`、`s15_remote_memory=PASS`、
  `container_acceptance=PASS`。
- 最新 Docker HTTP 真实调用：更新后的 DeepSeek Key 在重建后的 API 容器内返回中文回答，Run `d82a7f5c-bf71-43c9-9422-7c1fc9a9c7b8` 为 `completed` 且 `error=null`；其 Trace 含 3 个 DeepSeek model span，累计 input/output token 为 `6671/495`；
  `/health/ready` 返回 `runtime/redis/chroma/mcp=ok`，Prometheus `/metrics` 返回 200。
- Docker 运行中的 API、Redis、Chroma 均在 `rentalmind_rentalmind-network`；API
  `/health/ready` 返回 `runtime/redis/chroma/mcp=ok`。
- 前端 `npm run build` 在允许 esbuild 子进程的环境中通过；受限沙箱中的第一次
  `spawn EPERM` 是执行环境限制，不是源码构建错误。

## 当前必须如实保留的限制

1. 宿主机若继承 `HTTP_PROXY/HTTPS_PROXY/ALL_PROXY=http://127.0.0.1:9`，直接调用
   DeepSeek 会连接被拒绝；清除该失效代理或使用容器 API 后，真实调用正常。
2. API 没有登录认证，`user_id` 仍是客户端字段；因此不能宣称生产级多租户安全。
3. 成本单价没有配置时，指标会标记 `cost_pricing_configured=0`，不能把成本 0 当作
   免费。
4. 当前模型可能选择语义不理想的 Tool；真实评测报告保留失败，不用 Fake 结果覆盖。
5. Redis request claim 已能防止并发首次重复执行，并通过所有者令牌/CAS 完成防止过期旧 Worker 覆盖新结果；Worker 崩溃时的 PENDING 回收仍依赖 TTL，不能宣称 exactly-once。

## G1 评测契约专项（2026-10-26）

| Gate | 状态 | 证据 | 未满足项 |
|---|---|---|---|
| G1 评测契约、Fixture、故障注入与统计 | PASS（评测器范围） | `data/eval/scenario_contract_audit.json/.md` 覆盖 30 个唯一场景；`data/eval/g0_failure_classification.json`；离线契约基线 30/30；评测/工具测试 15 passed；全量回归 157 passed, 3 skipped，集成开关 159 passed, 1 skipped；S09/S14/S16 有确定性故障注入测试与真实定向报告 | 真实 DeepSeek S14 未主动调用 RAG，S09/S16 暴露重复调用与收口问题；这些属于后续 G3/G6/G7，不被 G1 评测器修正掩盖 |
| G2 Tool Schema、参数解析与有界修复 | PASS（边界与定向范围） | `data/eval/g2_tool_boundary_baseline.json/.md` 离线 30/30；非法参数字段级错误、单次修正和第二次终止有单测；S09/S28 真实报告保留参数/预算轨迹 | S28 已请求搜索→推荐，但第二步受 30 秒 Run deadline 拦截；S09 仍有重复公开证据查询，后续 G7 继续处理 |
| G3 能力候选集与领域路由 | PASS（定向范围） | `data/eval/deepseek_g3_routing_20261026.json`：S05、S20、S25、S30 真实 DeepSeek 4/4；路由单测 16 passed；离线 30/30 | 只覆盖重点路由场景；完整 30 场景整体质量需 G4～G10 继续验证 |

## G4 稳定身份与真实 Memory 生命周期专项（2026-10-26）

| Gate | 状态 | 证据 | 未满足项 |
|---|---|---|---|
| G4 房源身份、决策持久化与跨会话 Memory | PASS（当前单进程 Runtime + Docker Redis/Chroma 范围） | 离线 `data/eval/g4_memory_identity_baseline.json` 为 30/30；真实 DeepSeek S03/S04 `data/eval/deepseek_g4_identity_20261026.json` 为 2/2；远程 S15 `data/eval/g4_s15_remote_20261026.json` 为 1/1，证明排除原因从 A 会话写入并在 B 会话按 user_id 召回，其他用户隔离 | 不宣称多副本并发 CAS、隐式候选恢复或生产级身份认证；BGE 首次冷启动需要 10 秒 Memory 读写预算 |

## G5 合同事实与跨工具一致性专项（2026-10-26）

| Gate | 状态 | 证据 | 未满足项 |
|---|---|---|---|
| G5 合同金额、来源和歧义 | PASS（合同 Workflow 与重点回归范围） | 合同/评测测试 20/20；离线 S10/S11/S12/S13/S14/S21/S27 为 7/7；`deepseek_g5_s11_20261026.json` 修复后为 1/1；`ContractField.candidates` 保留冲突值与原文，S10/S12 回归通过 | 真实 DeepSeek S13/S14/S27 的合同/RAG 工具触发仍不稳定，已保留在 `deepseek_g5_contract_20261026.json`，由 G6 处理；不把模型未调用工具归因于合同解析器 |

## G6 RAG 触发与证据降级专项（2026-10-26）

| Gate | 状态 | 证据 | 未满足项 |
|---|---|---|---|
| G6 合同→RAG 顺序、按需触发与失败降级 | PASS（当前 Runtime/知识库 Fixture 范围） | 上下文/序列化测试 9/9；离线 S13/S14/S27 为 3/3；统一真实报告 `data/eval/deepseek_g6_rag_final_20261026.json` 为 3/3；S14 实际注入 RAG no_match，合同结果保留且未伪造引用 | 真实外部政策源、新鲜度和 Provider 多副本治理仍非本轮目标 |

## G7 韧性、预算与部分结果专项（2026-10-26）

| Gate | 状态 | 证据 | 未满足项 |
|---|---|---|---|
| G7 工具失败/超时、协议恢复、预算和部分结果 | PASS（单 Runtime 副本范围） | 离线 S09/S16/S28 `data/eval/g7_faults_final_offline_v2.json` 为 3/3；真实 DeepSeek `data/eval/deepseek_g7_faults_final_20261026.json` 为 3/3；定向 Runtime/评测/领域/工具回归 82/82 | 不宣称 exactly-once、多副本全局恢复或无限重试；真实评测使用明确 60 秒总预算，生产 API 默认预算未被放宽 |

## G8 提示注入边界与 Groundedness 专项（2026-10-26）

| Gate | 状态 | 证据 | 未满足项 |
|---|---|---|---|
| G8 正常/注入对照、权限边界与事实依据 | PASS（固定对照范围） | 离线对照 `data/eval/g8_security_pair_offline.json` 为 2/2；真实 DeepSeek `data/eval/deepseek_g8_security_pair_20261026.json` 为 2/2；结构化比较 `data/eval/g8_security_comparison_20261026.md` 确认两组均只使用风险工具、外部核验/法律结论均为 false；额外看房清单调用单独计为只读偏差 | 不宣称对所有自然语言注入变体的形式化证明；开放网页/MCP 内容仍需更多独立重复场景 |

## G9 Context 与 Planning 真实模型专项（2026-10-26）

| Gate | 状态 | 证据 | 未满足项 |
|---|---|---|---|
| G9 上下文压缩、复杂度门、多意图顺序与缺失信息澄清 | PASS（列明场景范围） | 离线 `data/eval/g9_planning_offline.json` 为 4/4；宿主机回归 169 passed, 3 skipped；真实 DeepSeek `data/eval/deepseek_g9_planning_final_20261026.json` 为 4/4；S21/S29 独立报告保留；Context smoke `data/eval/deepseek_context_smoke.json` 记录真实摘要调用与 compaction 事件 | 不宣称无限上下文、所有自然语言规划表达或独立并行调度；真实模型开放输入仍需后续稳定性评测 |

## G10 最终回归、真实质量与稳定性专项（2026-10-26）

| Gate | 状态 | 证据 | 未满足项 |
|---|---|---|---|
| G10 全量回归、30 场景真实 DeepSeek、重点场景重复稳定性与交付材料 | PASS（面试级交付范围） | 宿主机 `169 passed, 3 skipped`；离线 `data/eval/g10_full_offline.json` 为 30/30；真实 `data/eval/deepseek_g10_full_20261026.json` 为 27/30（90.0%）；8 个重点场景各 3 次 `data/eval/deepseek_g10_stability_20261026.json` 为 24/24；失败轨迹、Token/延迟和成本配置状态均保留 | S08/S09/S15 的真实全量问题仍在报告中；成本单价、认证、多副本 exactly-once、开放域泛化不在本阶段宣称范围 |
