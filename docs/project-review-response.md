# RentalMindAgentPy 项目现状逐项评审回应

> 历史审查记录：本文保留当时的逐项分析和旧证据，不作为当前测试数字的权威来源。
> 当前实现状态、最新命令和 Gate 结论以 [`goal-gates.md`](goal-gates.md) 与
> [`evaluation-observability.md`](evaluation-observability.md) 为准。

> 本文针对外部评审中提出的每一个问题，按当前仓库源码、测试和评测产物回答。
> 结论只描述当前实现，不把“设计文档中预留”当成“已经具备”，也不把离线 Fake LLM 的通过结果当成真实模型效果。

## 0. 评审口径与当前证据

### 当前可确认的证据

| 证据 | 当前结果 | 能证明什么 | 不能证明什么 |
| --- | ---: | --- | --- |
| `python -m pytest -q --disable-warnings --maxfail=1` | 128 passed、3 skipped | 进程内单元测试、Runtime 测试、领域测试和评测测试当前通过 | 不能证明真实 Redis/Chroma、真实 DeepSeek、多实例并发都通过 |
| `data/eval/last_report.json` | 16/16、100% | 16 个离线场景在当前 Fake/确定性工具和 Runtime 上通过 | 不能证明真实模型的意图、工具选择、回答质量 |
| 场景报告 | 29 次工具调用、7 个工具、全部 completed | 评测框架确实检查过工具轨迹和领域边界 | 不是线上吞吐/延迟基准，报告也没有建立 baseline |
| 跳过项 | 1 个 API 测试因当前 Python 环境缺 FastAPI；2 个 Memory 集成测试因未设置 `RENTALMIND_RUN_INTEGRATION=1` | 代码路径和显式启用条件存在 | 当前这次命令没有验证 FastAPI HTTP 入口，也没有完成 Redis/Chroma 实时验证 |

当前评测报告的 `baseline_status` 是 `not_established`。报告中所有分数为 1.0，主要是因为场景断言针对已知 fixture 和确定性行为；它不是“真实 Agent 已达到 100% 任务质量”的结论。

### 状态标记

- **已实现**：源码中已有可运行路径，且有测试或可观察产物支撑。
- **部分实现**：有数据模型、契约或局部实现，但边界没有完全闭合。
- **当前没有**：设计上提到过，源码中尚未形成可验证能力。
- **建议补充**：不是当前运行必需，但若要把项目描述成更扎实的 Agent 工程，需要补上的最小闭环。

## 1. 对总体五个问题的直接回答

### 1.1 设计是否合理：为什么需要这些模块，是否有更简单方案？

**回答：主线合理，但实现中同时存在必要模块和预留模块。**

当前真正解决租房 Agent 工程问题的主线是：

```text
用户请求
  -> Runtime 统一推进 RunState
  -> 模型选择能力
  -> Tool/Workflow 统一校验、授权、执行
  -> ToolResult 以模型协议消息回写
  -> EventLog 审计，Snapshot/Replay 恢复
  -> 受预算约束地继续循环或结束
```

这条链路是有价值的，不是单纯堆模块。`Runtime`、`RunState`、`EventLog`、`ToolExecutor`、预算和测试评测都直接服务于“模型调用不确定，但执行过程必须可控、可恢复、可解释”这个问题。

同时，`Plan`、`AGENTIC_TASK`、MCP、四层 Memory、RAG、Observability 都有一部分是能力预留或展示级实现，不能按成熟通用框架来表述。更简单的方案当然是“一个 API + 一次模型调用 + 几个函数”，但它无法回答本项目最重要的工程问题：工具失败怎么办、等待用户后怎么续跑、上下文超限怎么办、运行过程怎样审计、结果是否来自证据。

因此，**模块数量不是问题；问题是需要在叙事中区分核心闭环、领域能力和预留能力**。

### 1.2 工程是否扎实：职责、状态、失败和数据边界是否闭合？

**回答：单进程 Runtime 闭环较完整，持久化并发和外部副作用闭环还不够扎实。**

已闭合的部分：Runtime 是唯一推进 RunState 的组件；Reducer 负责合法状态迁移；EventLog 是运行事实的追加记录；Snapshot 是可校验的恢复加速投影；工具结果进入下一轮模型消息；预算、超时和失败终止都有状态和事件。

尚未闭合的部分：事件追加与外部工具副作用不是一个事务；Redis 锁没有续租；同一个 `request_id` 的首次并发请求没有原子 claim；同一 session 的新 Run 创建没有分布式原子协调；Trace 查询接口没有像 Run 状态查询一样强制资源归属校验；事件/快照只有版本字段，没有已验证的迁移注册表。

所以当前正确的表述是：**“具备事件驱动 Runtime 和可恢复协议的面试级实现”，不是“已经保证分布式 exactly-once 的生产系统”。**

### 1.3 设计是否过度：是否为了技术深度引入了超出业务需要的复杂度？

**回答：有一定预留，但没有必要删掉；需要收敛边界和叙事。**

对当前租房决策 Agent，最必要的是 Runtime、工具边界、预算/超时、可观察 EventLog、四层 Memory 中能证明生命周期的部分、RAG 的证据边界和领域 Workflow。MCP Server、多 Agent、复杂并行调度、通用工作流编排器、成熟分布式 exactly-once 都不是当前 MVP 必需。

仓库中的 `AGENTIC_TASK`、MCP Capability 抽象和计划编译器可以保留为扩展点，但不能把它们描述成已经成熟通用化。最简单的收敛方式不是删代码，而是在 README/简历/面试回答中明确：

1. 核心贡献是租房决策 Runtime 的控制边界；
2. Tool/Workflow/Memory/RAG 是围绕这条主线的领域能力；
3. MCP、持久化、多实例和真实模型评测属于当前已接入但仍有边界的扩展项。

### 1.4 项目是否有说服力：能否用测试和实验证明设计有效？

**回答：工程正确性证据已经有，真实 Agent 效果证据不足。**

已有证据包括 128 个自动化测试、16 个场景、工具轨迹断言、故障降级断言、Memory 生命周期断言、ContextSnapshot/EventLog 审计断言，以及当前 16/16 离线通过结果。

缺少的证据包括：真实 DeepSeek 回归结果、Redis/Chroma 每次 CI 的实时验收、真实复杂多意图的完成率、规划策略对比、上下文压缩关键约束保留率、RAG Recall/无关片段率、故障恢复成功率、真实 Token/成本和 P95/P99。当前报告足以证明“框架按预期运行”，还不足以证明“真实 Agent 在开放输入下可靠”。

### 1.5 面试是否经得起追问？

**回答：可以回答设计取舍，但不能把未验证项说成保证。**

面试时应主动承认四个边界：

- 事件日志是事实记录和重放基础，不等于外部副作用 exactly-once；
- `frozen=True` 主要保护顶层数据类，`RunState.metadata` 等嵌套内容仍不是深层不可变；
- 16/16 是离线确定性评测，不是真实 DeepSeek 的质量分数；
- Redis 锁、幂等 claim、多实例恢复和输出校验仍有待增强。

这种回答比声称“所有模块都生产级”更可信。

## 2. Runtime：事件、快照、状态机和主循环

### 2.1 为什么需要 Runtime？

`src/rentalmind/runtime/loop.py` 中的 `Runtime` 是模型调用、工具调用、回写、继续循环和结束运行的唯一控制中心。它避免了 API、Workflow、Memory 或 Tool 各自再维护一套 Agent Loop。

当前 Runtime 会：

1. 创建 Run 并发出 `RUN_CREATED/RUN_STARTED`；
2. 写入用户消息；
3. 根据复杂度门决定是否做理解/计划；
4. 组装上下文并调用模型；
5. 把助手响应记录为事件；
6. 校验并执行 Tool；
7. 把 `ToolResult` 变成 `role=tool` 消息并追加事件；
8. 回到下一轮模型；
9. 在最终回答、等待用户、失败、超时、预算耗尽或最大轮数时结束。

这部分不是过度设计，而是本项目最核心的 Agent 工程主线。

### 2.2 事件日志、快照和外部副作用是否一致？

**当前回答：Run 内部状态的一致性有协议；外部 Tool 副作用没有事务性 exactly-once 保证。**

当前机制如下：

- `EventLog.append` 按 Run 的递增 `seq` 写入事件；Redis 版本使用 WATCH/MULTI 校验序号并追加。
- `StateReducer` 根据事件计算下一份 `RunState`，Runtime 不允许其他组件直接推进状态。
- `_emit` 的顺序是“追加事件 -> Reducer 应用 -> 保存 Snapshot/active index”。
- 工具调用先记录 `TOOL_CALL_REQUESTED`，返回后记录 completed/failed/rejected，并把结果写入模型消息。
- 进程在工具执行成功、但结果事件尚未写入前崩溃时，事件日志只能证明“请求已发出”，不能证明外部工具是否已经生效。

因此，评审提出的四种故障中：

| 故障 | 当前行为 | 结论 |
| --- | --- | --- |
| 事件追加成功，Snapshot 保存失败 | Snapshot 写失败被记录日志；下次从旧 Snapshot 加事件尾或全量重放 | Run 内部可恢复，但 Snapshot 不是与 EventLog 原子提交 |
| 工具调用成功，进程在结果事件前崩溃 | 恢复时只能看到未闭合的 Tool Call | 不能证明工具是否已成功，也不能自动保证不重复执行 |
| 工具是读取型 | 重复执行通常只增加成本 | 风险较低但仍可能返回不同结果 |
| 工具产生外部副作用 | 可能重复创建、写入或通知 | 当前没有通用 exactly-once；必须依赖工具幂等键/业务去重 |

当前 ToolSpec 有 `idempotent` 字段，但 Runtime 尚未把它扩展为完整的“调用意图 ID + 幂等键 + 外部确认 + 恢复策略”协议。因此，**事件溯源解决了可审计和 Run 状态恢复，不等于外部副作用恰好执行一次**。

### 2.3 快照与事件日志是否有可靠恢复协议？

**当前回答：有基础恢复协议，但版本迁移和多实例所有权仍不完整。**

已经实现的恢复规则：

- `SessionSnapshot` 保存 `run_id`、`last_event_seq`、`state_hash`、`schema_version`。
- 恢复时检查 Snapshot 的 Run ID、状态哈希和最后事件序号。
- Snapshot 不存在、哈希不匹配或序号不一致时，Runtime 放弃该 Snapshot，从事件头开始重放。
- Snapshot 正常时，从 `last_event_seq + 1` 的事件尾继续重放。
- EventLog 是规范事实；Snapshot 只是可丢失的加速投影。
- 启动时 `recover_orphaned_runs` 会尝试获得 Run 锁；能获得锁的 RUNNING Run 会被终止，WAITING_USER Run 保留为可恢复。

尚未实现或仍有风险的点：

1. `schema_version` 字段已经存在，但当前没有经过验证的事件版本迁移注册表；旧事件结构变化时主要依赖当前解析器兼容。
2. Snapshot 保存不是 EventLog append 的同一事务；这可以通过重放兜底，但不能称为双写原子一致。
3. Redis 锁是带 TTL 的租约，但没有续租/心跳。长任务超过 TTL 后，旧进程可能仍在运行，另一个进程可以获得同一 Run 的锁。
4. 启动恢复根据“能否获得锁”判断是否存在执行者，没有 owner token、心跳时间和租约版本，因此多实例环境下可能误终止仍在运行的 Run。
5. 没有单独的“工具调用已完成但结果事件缺失”的恢复决策；这类调用只能进入人工/业务幂等处理。

所以目前应称为**Snapshot + Event Replay 的可恢复协议**，而不是完整的分布式恢复系统。

### 2.4 `frozen=True` 是否真的深层不可变？

**回答：不是。**

`RunState` 是 `@dataclass(frozen=True, slots=True)`，并且消息、计划等大量值对象使用 tuple，这是有益的。但 `RunState.metadata` 的类型仍是 `dict[str, Any]`，某些嵌套对象也可能包含可变字典/列表。`frozen=True` 只阻止 `state.metadata = ...`，不能阻止拿到字典后执行 `state.metadata["x"] = ...`。

当前 Runtime 主要依靠“Reducer 返回新对象”和边界序列化来避免误改，而不是依赖 Python 类型系统提供深层不可变保证。建议补充：在状态构造和反序列化边界递归冻结，或使用不可变 Mapping/tuple，并加入嵌套对象突变测试。

### 2.5 Runtime 目前需要补哪些测试？

建议列为 P0 的测试：

- Event seq 在并发追加和恢复后严格连续；
- Snapshot 落后、损坏、哈希错误时从 EventLog 重放得到同一状态；
- Snapshot 保存失败不影响后续恢复；
- Tool Call 请求事件存在但结果事件缺失时，恢复行为明确且不会无条件重试副作用工具；
- 相同 `request_id` 的两个首次并发请求只有一个真正执行；
- 两个请求同时恢复同一个 WAITING_USER Run 只有一个成功；
- 多实例锁续租、过期、旧 owner 释放锁的行为；
- `RunState` 嵌套 metadata 无法绕过状态边界修改。

## 3. API 入口与 Run 并发控制

### 3.1 Redis 锁是否有租约续期和过期处理？

**当前没有完整续租。** `RedisRunLock` 使用随机 token、`SET NX EX` 和 Lua token 校验释放，能防止错误 owner 删除锁；但没有后台 heartbeat/renew。TTL 到期后旧任务不会自动停止，新的请求可能获得锁。

需要补：锁 owner token 进入 Runtime 执行上下文；每隔 TTL 的三分之一续租；续租失败立即取消 Run；释放时校验 token；事件记录 lease lost。若暂时不实现，应把最大 Run 时长硬性限制在锁 TTL 以内，并在文档中明确这是当前约束。

### 3.2 两个请求同时创建 Run 是否原子？

**当前不是。** `/v1/chat` 先读取 active run，再执行 `runtime.run`；初始 Run 的 active index 设置发生在 Runtime 流程中。两个新请求可以同时读到“没有 active Run”，然后各自创建 Run。进程内 semaphore 只能限制当前进程并发，不能解决多副本竞争。

需要补：以 `(user_id, session_id)` 为 key 的 Redis 原子 claim，或者把“检查 active + 创建 Run + 写 active index”放进 Lua/事务；同一 session 是否允许多个独立 Run 必须成为显式策略，而不是竞争结果。

### 3.3 `request_id` 能否避免重复副作用？

**只能防止已有完成结果的重试，不能防止两个首次并发请求。** 当前 API 是 `get -> 执行 -> put(NX)`。两个请求都可能在 `get` 阶段看到空值，然后都调用模型和工具；后写入者虽然不能覆盖第一份结果，但副作用已经发生。

需要补：幂等记录增加 `PENDING/COMPLETED/FAILED` 状态和 owner token，使用 Redis `SET NX` 原子 claim；已有 owner 的请求等待或返回 409/202；只有 owner 可以提交最终响应；超时后用租约恢复 claim。对写工具还要把 `request_id` 或稳定 `operation_id` 传给工具。

### 3.4 `run_id` 是否验证了用户和资源归属？

**部分做到。** `Runtime.resume` 和 `Runtime.inspect` 会校验 `user_id/session_id`；Run 状态接口支持传入这两个查询参数；Task 状态接口也会校验归属。

但当前 API 没有真正的认证系统，`user_id` 是请求字段；`/v1/runs/{run_id}/trace` 直接按 run_id 读取事件，没有同等的用户/session 归属检查。因此 Trace 端点存在隐私边界缺口，不能按生产级多租户 API 描述。

需要补：从认证主体而非客户端任意字段得到 user_id；Trace 查询也先执行 Run ownership check；Memory、Task、EventLog 查询统一使用同一授权策略。

### 3.5 API 并发专项测试当前是否存在？

**当前测试覆盖了部分恢复/错误路径，但没有足够的分布式竞争证据。** 评审要求的“同一 session 并发创建两个 Run”和“两个请求同时恢复同一个 WAITING_USER Run”应作为新增专项测试；还应加“同一 request_id 首次并发 claim”和“锁过期后旧任务不得继续提交结果”。

## 4. Context：上下文组装与预算裁剪

### 4.1 当前的优先级设计是什么？

`ContextAssembler` 将 Provider 按固定 priority 排序，当前大致是：Transcript、Task、Planning、Understanding、Memory、Capability Catalog。每个 Provider 可以有自己的 token budget，Assembler 还可以按全局 token budget 省略低优先级块。

`RunContextCompactor` 在消息较多或估算 token 达到 soft limit 时，压缩旧消息，保留最近消息，并调整切点避免把 tool result 与其 assistant tool call 拆开。完整 transcript 仍留在 `RunState/EventLog`，压缩只用于后续模型上下文。

这解决了“上下文超长”和“Tool 协议消息断裂”两个工程问题。

### 4.2 固定优先级是否足以保证上下文质量？

**不足。** 固定 priority 只能表达工程上的默认顺序，不能判断某条历史约束对当前请求是否重要。当前 Transcript 还可以在 `preserve_transcript=True` 时绕过全局预算；消息 token 主要用字符长度除以 4 估算，不是 provider tokenizer 的精确值。

当前可能出现的风险：

- 历史中间约束被压进摘要后表达不完整；
- 工具结果过长挤压任务或安全信息；
- Provider 被省略，但只记录了 provider 名称，没有结构化的“为什么省略”；
- 摘要中有 `confirmed_constraints` 等字段，但目前没有自动校验它们与原始约束一致。

建议补成分区预算：系统/安全硬预算、当前任务硬预算、最近对话预算、关键历史事实预算、工具 schema 预算、工具结果预留预算。对每个被省略块记录原因、估算 token 和恢复策略，并增加“压缩前后关键预算/区域/房型/排除原因保留率”测试。

### 4.3 摘要 LLM 调用是否被完整观测？

**当前没有完全纳入主模型 Trace。** `LLMContextSummaryClient` 会调用一次无工具 LLM，并受 timeout/max_chars 限制；但它返回的 usage 没有像主模型 `MODEL_CALL_COMPLETED` 那样单独投影为 ModelSpan，因此当前 Token/成本统计可能漏掉 Context Compaction 的模型消耗。

需要补：增加 `CONTEXT_SUMMARY_MODEL_CALL_STARTED/COMPLETED/FAILED` 或统一的 model span，并把 provider、input/output token、耗时、失败原因计入 Trace/Metrics/成本。

## 5. Understanding + Planning：复杂请求、多意图和计划校验

### 5.1 普通请求是否被强制调用独立意图 LLM？

**没有。** `HeuristicComplexityClassifier` 先识别连接词、顺序词、歧义词和编号列表。简单请求直接进入 Runtime 模型循环；复杂请求才调用一次 bounded understanding。默认使用规则版 understanding，也可以注入 `LLMRequestUnderstanding`。

这是合理的成本/延迟取舍，但复杂度门本身是正则启发式，不是完整语义理解器。

### 5.2 复杂度门会不会漏掉复杂中文表达？

**会。** 当前信号集中在“并且、同时、然后、或者、哪个”等显式词，以及编号列表。隐含多目标、长句中的指代、没有连接词的并列目标、口语省略都可能被判为 simple；反过来，普通句子包含“还是/然后”也可能被误判为需要理解。

现有规则版领域理解还存在已知边界：主要关键词分类；按相邻意图建立关系；`conflicts_with` 没有真正生成；复杂中文可能被错误切分；缺失输入记录了但不一定自动转 WAITING_USER；没有缓存是有意设计选择，不是当前缺陷。

需要补：建立一份真实中文请求标注集，统计复杂度门 false positive/false negative；不确定时走一次 bounded LLM understanding 或直接 ASK_USER，而不是静默按 simple 执行。

### 5.3 Intent 依赖和冲突是否完整？

**部分实现。** `IntentSet`、`IntentRelation` 和 `Plan` 支持关系；规则实现能识别简单独立/顺序依赖。但当前关系基本是相邻意图之间的链式关系，不支持真正的并行调度，也没有可靠的 `conflicts_with` 产出。

因此，“识别了多意图”不等于“已经并行执行多意图”。当前 Runtime 仍由模型逐轮选择工具，Plan 主要是 advisory/受验证的结构，而不是完整 DAG 调度器。

### 5.4 `PlanValidator` 是否证明了计划语义正确？

**不能。** 当前 `PlanValidator` 能检查版本、唯一 step ID、依赖存在、无环、能力名称存在、最多一个 RUNNING step 等结构约束；它不能证明：

- 原始用户目标都被覆盖；
- 每个 step 的输入要求可满足；
- 依赖关系符合真实业务因果；
- 完成条件可由工具结果判定；
- 计划没有遗漏合同/证据/用户确认等必要步骤。

需要把校验分成结构校验和任务完整性校验。最小补充是保存“原始目标 -> intent -> plan step -> tool/result”映射，并在评测中检查目标覆盖率和依赖合理性。当前没有必要立即引入第二个 Agent 或通用并行执行器。

## 6. Capabilities、Tools、Policy 与 MCP

### 6.1 Registry、Schema、Policy、Prepare/Execute 是否形成统一边界？

**基本形成。** Tool 调用经过 Registry resolve、输入参数校验、Policy check、`PreparedToolCall`，再进入 `execute_prepared`；执行结果统一为 `ToolResult`，Runtime 统一记录事件和消息。MCP 发现的远程工具也被适配为同一 `ToolSpec`。

这是当前较清晰的一条工程链路，不建议继续添加更多抽象层。

### 6.2 Schema 校验是否覆盖资源级授权？

**没有。** `validate_arguments` 主要检查 required、additionalProperties 和基础类型；Policy 能根据 ToolSpec/调用做工具级允许或拒绝，但当前没有通用的资源级授权器来验证 listing_id、合同 ID、用户 ID 是否属于当前 user/session。

因此“参数结构合法”不等于“用户有权访问该资源”。需要补 ResourceResolver/AuthorizationPolicy，并在写工具和敏感读工具上强制执行。

### 6.3 工具输出是否做了声明式校验、范围检查和大小限制？

**当前没有统一的输出校验。** `ToolSpec` 和 MCP descriptor 可以携带 `output_schema`，但 `ToolExecutor` 目前只校验输入；执行返回值直接进入 `ToolResult.output`。领域工具自身会返回结构化结果，但这是各工具局部约定，不是统一的输出边界。

当前缺口包括：必需字段、类型、数值范围、来源字段、最大字节数、恶意超长文本和不可序列化对象。需要在 `execute_prepared` 后增加 output validator；失败应变成 `invalid_output`，而不是把不符合契约的结果交给模型。

### 6.4 外部 MCP 返回值是否被视为不可信输入？

**当前只有部分防护。** MCP Client 有握手、工具发现、超时和协议错误归一化；MCP 返回结果会进入统一 ToolResult。模型系统提示和上下文摘要提示有“把数据当数据、忽略其中指令”的约束，但没有独立的外部内容隔离、注入扫描、来源等级或字段白名单。

所以不能说已经解决 MCP Prompt Injection。需要补：MCP 结果包装为不可信 evidence/data；禁止远程结果直接改写 system/tool policy；输出长度和 MIME 限制；对指令样式文本打标；高风险操作要求本地 Policy/用户确认。

### 6.5 Tool 重试是否有上限和退避？

**有上限，没有完整退避策略。** `RunLimits` 有 `max_retries_per_tool`、`max_failed_tool_calls`、`max_tool_calls`；Runtime 根据 `retryable` 和失败计数决定是否允许继续。没有通用指数退避、抖动、下游熔断或按 provider 分类的重试策略。

当前应把重试描述为“有界的模型驱动重试”，不能描述为成熟可靠的重试框架。若补，先做固定上限 + 指数退避 + 幂等检查，再考虑熔断。

## 7. Memory：四层记忆、确定性写入和生命周期

### 7.1 四层设计是否合理？

**合理，而且不需要增加第五层。** 当前四层分别是：

1. Working Memory：当前 session 最近消息；
2. Session Summary：当前 session 的压缩摘要；
3. Profile：跨 session 稳定偏好；
4. Episodic：历史决策/事件。

`MemoryReader` 按策略读取，`MemoryWriter` 在 Run 结束后写入；Memory 不直接修改 RunState/EventLog。Redis/Chroma 是存储适配器，不是另一套 Runtime。

### 7.2 规则提取是否会漏偏好或误写？

**会，这是当前明确的精度边界。** `RuleBasedMemoryCandidateExtractor` 主要识别“以后/长期/喜欢/偏好/不考虑”等显式表达，并跳过明显 PII；它不会把所有本轮约束都写成长期偏好，这是为了降低误记。

代价是：

- “我一般不考虑顶层”这类自然表达可能漏掉；
- 复杂否定、条件偏好、时间限定可能误抽；
- 规则抽出的 confidence 是固定等级，不是校准后的概率。

建议保持规则版作为安全 fallback，同时加入小规模人工标注评估；若接入 LLM 提取，必须要求结构化候选、来源 Event ID、置信度、过期时间和用户确认策略，不能让 LLM 直接写长期 Memory。

### 7.3 读取关键词是否会把当前上下文和历史记忆混淆？

**存在风险。** Memory query 会带原始用户请求和 intent types，策略可以决定读哪些层；但“上次为什么没有选那套房”和“刚才为什么排除这套房”在语义上可能相似，单靠关键词或 embedding 不能保证指向正确事件。

当前 S15 场景覆盖了跨 session 的排除原因和用户隔离，但它是一个已知 fixture。需要增加“当前 Run 优先于历史事件”“历史事件必须带 session/user/source/time”“不确定时询问用户”的规则，并测试同名房源、旧房源和冲突偏好的召回。

### 7.4 Memory 是否支持纠正、删除、冲突和过期？

**部分支持数据生命周期字段，不支持完整用户纠错产品闭环。** Profile/Episodic 模型有 version、status、source_event_id、时间等字段，Profile 合并会去重；但当前没有面向用户的查看/纠正/删除 API，也没有对每个偏好统一的有效期和冲突解决策略。向量删除能力在存储层存在，但没有完整的“删除逻辑记录 + Chroma 索引同步 + 审计事件”闭环。

特别是房源价格、房源状态、历史决策都可能过期，当前主要靠记录时间和领域上下文，而不是硬性 freshness policy。

需要补：Memory 管理接口、软删除/撤回事件、冲突状态（新偏好覆盖旧偏好但保留历史）、TTL/有效期、来源和 confidence 展示，以及跨用户隔离测试。

### 7.5 Embedding 当前是真实还是测试实现？

**两种实现都存在。** `HashEmbeddingProvider` 是稳定的离线/测试 embedding；项目也支持 BGE/sentence-transformers 和 OpenAI-compatible embedding 配置。当前离线测试和部分默认配置可以使用 hash，因此通过测试不能推出语义 embedding 质量已经验证。

需要在真实环境的报告中明确 provider、model、dimension 和索引版本，并做语义检索 Recall/Precision 或至少 Top-k 命中率评测。

## 8. Knowledge/RAG：切分、证据和降级

### 8.1 当前 RAG 做了什么？

当前 Knowledge 模块提供：

- `KnowledgeDocument/KnowledgeChunk` 数据模型；
- 按段落和最大字符数切分的确定性 chunker；
- Chroma/内存 KnowledgeStore；
- embedding 检索和 score threshold；
- `doc_id/title/source/source_type/version/effective_date/domain/metadata`；
- 返回 `[chunk_id]` citation；
- `search_rental_knowledge` 作为统一 Tool，明确不查实时房源、不作法律结论；
- RAG 失败时保留已有合同/房源结果，并在结果中标出限制。

### 8.2 当前切分是否是完整结构化 Markdown 切分？

**不是。** 当前 `chunk_document` 主要按空行分段，过长段落按字符截断；它没有完整的 heading 层级继承、表格结构保护、跨 chunk overlap 或复杂 Markdown 语义解析。因此文档介绍中应称为“确定性段落切分 + 来源元数据”，不能夸大成通用高质量文档解析器。

### 8.3 Disclaimer、版本和时效是否真正影响回答？

**字段和提示已有，强制策略不足。** Tool 返回 `limitations`、`knowledge_status`、`knowledge_base_version` 和 citation；chunk 保存 version/effective_date。模型提示要求保留 citation、不要补写未命中事实。

但当前没有统一 freshness policy 去判断文档是否过期，也没有硬性 Policy 阻止模型在 `no_match`、fallback 或过期状态下给出确定结论。需要把降级状态提升为结构化 EvidencePolicy：

- `matched + current`：允许引用对应 chunk；
- `no_match/low_score`：要求说明未找到证据或请求澄清；
- `stale`：只能作为历史参考；
- `fallback/unavailable`：禁止包装成权威结论，必要时拒绝/转人工。

### 8.4 是否能证明检索质量？

**当前不能。** 现有场景检查 citation、RAG on demand 和失败可见性，但没有独立的标注 query 集、Recall@k、MRR/Hit@k、无关片段比例、过期文档命中率和关键问题证据覆盖率。

建议补 20～30 个租房规则 query，标注正确 doc/chunk，分别评估 hash、BGE 和阈值；至少记录 top-k 命中率、无关结果比例、no-match 校准和 citation 可追溯率。

## 9. Domain：租房业务逻辑和数据可信度

### 9.1 当前房源数据是什么？

**当前是本地 fixture/迁移数据，不是实时房源服务。** 项目使用 RentalMind 迁移的 schema/normalized 数据和内存/Redis 决策存储；领域工具可以搜索、推荐、比较、风险检查和合同审查，但默认不会连接真实房源平台。评测报告中也明确有 `non_live_fixture` 检查。

因此面试中应称“基于可复现房源数据集的租房决策 Agent”，不能称“实时房源聚合平台”。

### 9.2 房源推荐规则是否清晰？

基本清晰：硬约束如预算、区域、户型先过滤；软偏好如采光、通勤、标签用于评分和排序；结果返回结构化评分维度和代理指标。S01/S02/S05 等场景验证了预算约束、空结果和排序一致性。

仍需明确两点：评分是产品规则，不是客观“性价比”；采光、通勤等字段是 fixture 中的代理值，不是实时测量。未知字段不能默认为满足。

### 9.3 房源真实性、来源冲突和公共证据如何处理？

当前 `search_public_evidence`/验证 Workflow 能表达 source URL、evidence association 和 unknown；S07/S08/S09 检查了同名小区不归因、搜索失败保留未知状态和不把未知标成安全。

但公共证据源默认可能不可用，且房源主体数据仍是本地 fixture。不同来源的时间、可信等级和冲突合并没有形成通用 evidence resolver。需要补 source trust、observed_at、conflict 状态和证据到结论的映射。

### 9.4 合同审查是否引用原文证据？

合同 Workflow 会提取字段、保留 source excerpt、标记 extracted/ambiguous/missing，并比较合同与已选房源信息；S10/S11/S12 覆盖金额不一致、字段歧义和缺少房源上下文。

它是结构化风险提示，不是法律意见。当前还需要确保每个风险结论都能回指合同片段和规则/知识 chunk；不能只返回一个风险等级。

### 9.5 确定性规则和 LLM 语义判断的边界是什么？

当前较合理的边界是：代码负责预算过滤、字段校验、权限、状态迁移、工具协议和明确风险规则；LLM 负责用户语言理解、工具选择、摘要和自然语言解释；外部证据和法律/安全结论必须保留来源和不确定性。

需要把这条边界写进领域契约，并在输出中区分 `verified/derived/unknown/ambiguous`，避免 LLM 把确定性 fixture 代理值说成事实。

## 10. Resilience：故障、重试、预算和服务保护

### 10.1 当前有哪些故障保护？

Runtime 已有：

- `max_iterations`；
- `max_tool_calls`；
- `max_failed_tool_calls`；
- `max_retries_per_tool`；
- Run timeout 和 tool timeout；
- LLM/Tool/Memory/RAG 的结构化失败事件；
- 取消时补齐 active tool call 的 cancelled result；
- Context compaction 失败时 deterministic fallback；
- 超预算或超循环时终止；
- 领域结果在证据搜索/RAG 失败时保留部分结果。

这些是单次 Run 的失败隔离，已经被部分测试和 S09/S14/S16 场景验证。

### 10.2 为什么没有经典 Circuit Breaker？这个理由是否完整？

**当前不能只用“没有自动重试，所以不需要熔断”来解释。** 即使单次调用不自动重试，模型也可能在下一轮再次选择同一个失败工具；多个用户也可能同时击穿同一个失效下游。熔断解决的是持续故障时的整体保护，不只是重试次数。

当前确实没有通用 Circuit Breaker、全局 Rate Limit 或跨进程并发隔离；只有单 Run 预算和单进程 API semaphore。因此准确表述是：**MVP 先用单 Run 上限和明确失败返回避免无限循环，尚未实现服务级熔断/限流。**

建议补充顺序：provider/tool 维度的错误窗口和 open/half-open 状态、指数退避、全局并发/速率限制、隔离慢工具的 worker pool；面试项目不必引入复杂库，但至少要有一个故障保护测试。

### 10.3 预算是调用前还是调用后？

工具次数、失败次数和循环次数是在调用前/调用过程中受上限约束的；LLM token usage 只能在 provider 返回后记录，当前没有调用前 token 预留或成本额度预扣。因此可能出现“调用已经发出，返回后才发现累计成本超预算”。

若要做成本预算，应在请求前按上下文估算做 admission check，返回后按实际 usage 结算，并在事件中区分 estimated/actual。

## 11. Observability：Trace、Metrics、成本和 Prometheus

### 11.1 当前实现了哪些观测能力？

已实现：

- EventLog 作为唯一运行事实；
- `TraceProjector` 把事件投影为 RunTrace、ToolSpan、ModelSpan；
- `MetricsAggregator` 汇总 Run 数、状态、模型调用、Token、工具成功率、provider 统计；
- `CostCalculator` 可按 provider 价格表估算成本；
- `/v1/runs/{run_id}/trace`、`/v1/observability`、`/metrics` 接口；
- Prometheus 文本格式输出；
- 基于失败和延迟的告警/建议数据结构。

这证明项目不是只有 print 日志，而是有从 EventLog 投影观测数据的路径。

### 11.2 成本、延迟和 Token 数据准确吗？

**只能说部分准确。** DeepSeek 主模型若返回 usage，会记录 input/output token；Fake LLM 通常没有真实 usage。成本需要显式传入价格表，API 默认 `MetricsAggregator()` 没有 provider pricing，因此 estimated cost 可能为 0。成本模块的定义是估算，不是账单金额。

延迟可以从事件时间戳和工具 duration 计算，但当前聚合重点是平均延迟；报告没有自动持久化 P95/P99、超时率、按 provider/工具分位数。Context Summary 的 LLM 调用还未作为独立 ModelSpan 计入。

### 11.3 事件字段是否足够？

主模型事件、工具请求/结果和 Run terminal 事件已经包含较多信息：provider、finish reason、usage、tool name、call id、duration、错误码、状态和原因。它足以支撑当前 Trace。

仍需补：request correlation、model name/version、重试序号、lease owner、预算前后余额、摘要模型 usage、外部 source/evidence id、脱敏后的输入输出摘要。原始用户消息和工具结果可能包含敏感信息，当前没有统一 redaction、访问控制和保留策略。

### 11.4 Metrics 的建议是否经过验证？

当前 `Suggestion` 是基于规则阈值的启发式提示，例如失败次数较多时建议检查依赖；没有闭环记录“建议是否采纳、采纳后指标是否改善”。所以它是诊断提示，不是经过实验验证的自动优化系统。

## 12. Evaluation：场景回放、确定性断言和真实模型质量

### 12.1 当前评测框架实际检查什么？

当前评测 Runner 使用真实 Runtime，载入 JSON 场景，收集 EventLog，检查：

- 预期工具是否出现、顺序是否合理；
- 工具参数/结果是否满足领域约束；
- 失败工具是否以结构化状态保留；
- RAG citation、fallback 和证据关联；
- Memory 生命周期、用户隔离和 source event linkage；
- ContextSnapshot/事件链是否可观察；
- 最终 Run 是否完成或按预期等待/失败。

因此它比只比较最终答案字符串更有价值。

### 12.2 16/16 是否代表 Agent 质量 100%？

**不代表。** 当前 `data/eval/last_report.json` 的 16 个场景全部通过，覆盖推荐、空结果、排除决策、风险、公共证据、合同、RAG、Memory、工具超时等已知场景；工具调用总数为 29，全部是预设 fixture/确定性脚本。

这证明“已定义的工程断言通过”，不证明开放输入下：

- 意图理解正确；
- 工具选择和参数在自然语言变体下正确；
- 最终回答事实完整、表达自然；
- 真实 DeepSeek 在网络抖动、长上下文和复杂中文下仍稳定。

### 12.3 当前是否有真实 DeepSeek 回归评测？

**当前没有形成可复现的真实模型评测报告。** 项目有 DeepSeek adapter 和可配置 API key，但当前全量测试及 `last_report` 主要使用 Fake/Scripted LLM。真实模型调用应单独标记成本、时间和随机性，不能与离线 deterministic 报告混在一起。

### 12.4 当前是否有任务质量指标、RAG 指标、恢复指标？

**目前不足。** 已有的分数维度是 `task_completion/tool_correctness/groundedness/fault_tolerance` 等场景分数，缺少开放式质量的标注或 judge 证据；没有独立 RAG Recall@k/无关比例；没有跨进程恢复成功率；没有真实 cost/P95 统计；baseline 也未建立。

建议把评测拆两层：

**工程正确性层**：状态、事件序列、权限、预算、超时、恢复、降级和 citation。

**Agent 任务质量层**：意图/约束抽取准确率、工具选择/参数准确率、目标完成率、事实错误率、澄清率、人工/LLM judge、真实 latency/cost。

先建立约 30 个代表性中文场景，再做真实 DeepSeek 小样本回归；报告中同时给出通过率、工具参数准确率、关键事实保留率、超时率、P50/P95、平均成本和失败恢复率。

### 12.5 是否有设计对比实验？

**当前没有 baseline。** `last_report.json` 已明确 `baseline_status: not_established`。应至少补一个对比：

- 每次都调用完整规划 vs 复杂度门后再规划；或
- 不压缩 transcript vs 当前 RunContextCompactor；或
- 规则 Memory 提取 vs LLM 候选提取。

对比指标应与成本、延迟、目标覆盖率、关键约束保留率和错误率绑定，而不是只展示模块数量。

## 13. 跨模块问题

### 13.1 “确定性的归代码，概率性的归 LLM”边界是否清楚？

**方向清楚，仍需写得更细。** 代码应负责身份、权限、schema、状态、预算、硬约束过滤、来源和证据状态；LLM 应负责自然语言理解、能力选择、摘要和解释；不确定语义和证据不足必须显式输出 unknown/ambiguous/needs_user。

当前领域工具已经大量采用结构化状态，但统一的 evidence status、confidence、source linkage 尚未覆盖所有工具。建议在 ToolResult/WorkflowResult 层统一这些字段。

### 13.2 EventLog、Snapshot、Trace 和 Evaluation 是否重复？

职责应明确为：

| 组件 | 唯一职责 |
| --- | --- |
| EventLog | Run 的追加事实和审计来源 |
| RunState | 当前状态投影，Runtime 的执行输入 |
| Snapshot | EventLog 的可丢失恢复加速投影 |
| Trace | 从 EventLog 只读投影出的诊断视图 |
| Metrics | 从 EventLog/Trace 聚合的统计视图 |
| Evaluation | 对一次或多次运行是否满足场景预期做判断 |

当前 Trace/Metric 没有另起一套运行事实，这是正确方向；需要补的是敏感数据访问、保留周期和查询性能策略。

### 13.3 模块数量是否等于通用框架复用能力？

**不等于。** 当前更准确的定位是“面向租房决策场景的可审计 Agent Runtime”，不是通用 Agent 平台。Registry、Runtime、EventLog、ToolExecutor、Memory contract 可以复用；推荐、合同审查、风险检查、房源证据和评测断言是 RentalMind 领域实现。

### 13.4 当前最缺少的量化证据是什么？

按重要性排序：

1. 并发创建/恢复/幂等 claim 的成功率和重复执行率；
2. 真实 DeepSeek 多轮场景的任务完成率、工具参数准确率和事实错误率；
3. Context compaction 前后关键约束保留率；
4. RAG Recall@k、无关片段率、citation 可追溯率；
5. 故障注入后的恢复成功率和部分结果保留率；
6. 真实 input/output token、成本、超时率、P95/P99；
7. 规划 gate 和 always-plan 的成本/质量对比；
8. Memory 误写、漏写、跨用户泄漏和纠正成功率。

## 14. 面试官最可能追问的八个问题及当前可答版本

### 14.1 为什么自己实现 Runtime，而不是直接使用 LangGraph？

回答应是：项目重点不是重新发明图编排，而是学习并控制 EventLog、Reducer、工具协议、预算、等待用户恢复和可审计边界。LangGraph 等框架可以替代部分循环，但当前项目需要展示这些机制的实现和取舍。也要承认自建 Runtime 的维护成本，以及当前分布式 exactly-once 尚未解决。

### 14.2 有了事件溯源，如何避免恢复时重复调用工具？

回答应是：事件日志能识别已记录的请求和结果，但对“外部成功、结果事件未写入”的窗口不能凭空判断；因此读工具可按幂等策略重试，写工具必须带 operation id/幂等键并由工具端去重，或进入人工确认。当前项目只有基础 `idempotent` 元数据，尚未形成通用 exactly-once。

### 14.3 为什么复杂度门用规则，而不是每次都让 LLM 理解？

回答应是：普通单目标请求不需要额外一次模型调用，规则门可以控制成本和延迟；复杂/歧义请求才走 bounded understanding。代价是规则会漏掉隐含复杂表达，所以需要标注集和不确定时的升级策略。当前这项对比实验还没有建立。

### 14.4 Transcript 不能随便省略，但上下文有限怎么办？

回答应是：canonical transcript 留在 RunState/EventLog，不删除事实；模型上下文使用 RunContextCompactor，将旧消息摘要、保留最近消息，并保持 assistant tool call 与 tool result 的协议配对。当前还需要补关键约束保留率和分区预算测试。

### 14.5 为什么没有经典熔断器？

回答应是：MVP 先通过单 Run 的 max calls、retry、timeout 和结构化降级避免无限循环；但这不解决跨用户持续下游故障，因此当前确实还缺 provider 级熔断、限流和并发隔离，不能声称“完全不需要熔断”。

### 14.6 正则提取的 Memory 如何保证准确？

回答应是：规则只抽取显式、低风险、带长期标记的候选，且不直接把普通约束写入长期 Profile；来源 Event ID、版本和合并逻辑降低误写影响。它不能覆盖复杂自然语言，所以需要人工标注、LLM 候选提取、用户纠正和过期策略。

### 14.7 确定性断言都通过了，为什么还需要真实模型评估？

回答应是：确定性测试证明 Runtime 和工具边界没有违反契约；真实模型评估才覆盖意图理解、工具选择、参数生成、自然语言表达、随机性和真实 Token/延迟。当前 16/16 只能证明第一层的大部分场景。

### 14.8 项目的核心技术贡献是什么？

建议回答：把一个租房决策 Agent 的不确定模型行为放进统一、可审计、可恢复且有预算边界的 Runtime；用结构化 Tool/Workflow、证据与 Memory 契约把“模型决定”和“代码保证”分开；再用事件链评测而非只看最终文本验证工具轨迹、故障降级和跨会话记忆。

## 15. 需要补充的执行计划

### P0：先补会影响“工程闭环”可信度的问题

1. Redis Run Lock 续租、owner token、lease lost 终止；
2. 同一 `(user_id, session_id)` 的 Run 创建原子 claim；
3. `request_id` 的 PENDING/COMPLETED 并发幂等 claim；
4. Trace/Task/Memory 查询统一 ownership/auth 边界；
5. 工具输出 schema、大小和序列化校验；
6. Tool Call 结果缺失、写工具幂等键和恢复策略；
7. Snapshot/Event schema migration registry；
8. 以上每项增加并发、故障注入和恢复测试。

### P1：补“真实 Agent 有效性”证据

1. 约 30 个中文代表场景：单目标、多意图独立、多意图依赖、冲突、缺失信息、RAG 降级、恶意文档、超长上下文、重复请求、计划失败恢复；
2. 真实 DeepSeek 小样本回归，记录模型版本、温度、输入输出 token、成本、延迟和失败；
3. 规则 gate vs always-plan 对比；
4. Context compaction 关键约束保留率；
5. Memory 误写/漏写/跨用户隔离/纠正；
6. RAG Recall@k、无关片段率、citation 追溯率；
7. Redis/Chroma 集成测试在 Docker Compose CI 中默认可运行，而不是仅通过环境变量手动开启。

### P2：收敛项目叙事和生产化边界

1. README 明确“单进程/可选 Redis 持久化/非生产级多副本”；
2. 把 P95/P99、真实成本、Provider 成功率和摘要调用 usage 加入观测报告；
3. 增加敏感字段脱敏、Trace 访问控制和保留策略；
4. 明确本地房源 fixture、公共证据可能不可用、合同结果不是法律意见；
5. 面试中不把 MCP adapter 说成 MCP Server，不把 RAG tool 说成已经提供标准 RAG MCP 服务。

## 16. 最终结论

这个项目**值得作为 Agent 开发工程项目展示**。它不是“只有几个工具函数”，已经具备 Runtime、事件审计、工具协议、预算控制、Context Compaction、四层 Memory、RAG、领域 Workflow、MCP client adapter、评测和观测的完整主线。

但当前最准确的评价是：

> **设计覆盖面已经达到面试项目需要，单进程 Runtime 和离线工程评测比较扎实；持久化并发、外部副作用 exactly-once、工具输出安全、真实模型质量和服务级保护仍是部分实现或未验证项。当前最大的缺口不是再增加模块，而是把这些边界做成可重复的实测证据。**

如果只补一件事，优先完成一条真实 DeepSeek 驱动的端到端租房任务：先按预算筛选房源，再根据通勤/证据进行比较，信息不足时 WAITING_USER，工具失败时保留部分结果，重启后继续恢复，并输出完整 Trace、Token/成本和评测结果。这样能同时证明 Runtime、Tool、Memory/RAG、Workflow、Resilience 和 Observability，而不是继续罗列组件。
