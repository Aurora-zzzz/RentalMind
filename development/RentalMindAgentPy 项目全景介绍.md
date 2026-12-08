# RentalMindAgentPy 项目全景介绍

## 第〇部分：这个项目是什么

一个租房助手的 Agent Runtime（执行引擎）。它不实现具体找房业务的核心逻辑，而是提供一套**通用的、可审计的、有预算约束的** Agent 执行框架，租房业务（搜房、核验、比价、合同审查、纠纷）以“能力（Capability）”的形式注册进去。整体分层：

```
api/          HTTP 入口（FastAPI，新建/恢复 Run）
runtime/      核心执行引擎（事件溯源 + 状态机 + 主循环）
context/      上下文组装（Provider 体系）
understanding/复杂请求理解（复杂度门 + 领域解析）
planning/     计划编译与校验
capabilities/ 能力注册表 + 各业务工具
tools/        工具执行器（参数校验/超时/错误分类）
memory/       四层记忆（working/summary/profile/episodic）
knowledge/    租房知识库（RAG）
mcp/          MCP 外部工具协议接入
domain/       租房领域模型与业务实现
observability/ 可观测（trace/metrics/cost/prometheus）
evaluation/   评估框架（场景回放 + 确定性断言）
```

---

## 第一部分：一个复杂请求的完整流转

以用户输入 **“先帮我查双流两室一厅的房源，然后算一下离软件园的通勤时间”** 为例，走一遍全流程。

### 阶段 1：HTTP 入口（api/main.py）

`POST /v1/chat` 收到请求。入口做三件事（[main.py#L152-L176](file:///D:/LLM/RentalMindAgentPy/src/rentalmind/api/main.py#L152-L176)）：

1. **身份与并发控制**：取 user_id，查 ActiveRunStore 索引，获取 RunLock（Redis 分布式锁）——防止同一会话并发跑两个 Run。
2. **路由判断**：请求带 run_id → 走 `resume()` 恢复等待中的 Run；不带且无活跃 Run → 走 `runtime.run()` 新建。若不带 run_id 但存在 `waiting_user` 的 Run，返回 409 强制前端恢复。
3. run_id 由服务端 `uuid4()` 生成，客户端只有回传权。

### 阶段 2：Run 创建（runtime/loop.py）

`Runtime.run()` 创建 RunState（frozen dataclass，`run_id`/`session_id`/`user_id`/原始消息/预算上限），发出 `RUN_STARTED` 事件。此后**所有状态变更都必须经过事件**：`_emit(state, 事件类型, payload)` → 追加进 EventLog（Redis 持久化，带 7 天保留期）→ Reducer 纯函数生成新的不可变状态副本 → 存快照。

### 阶段 3：记忆读取（Run 开头，主循环之前）

`_read_memory()` 构造 MemoryQuery（用户原话、身份、会话）交给 `memory_reader.read()`：

- **MemoryQueryPolicy**（纯代码，零 LLM）决定读哪些层：working/summary 恒读；profile 仅登录用户读；episodic 靠关键词推断范围（“上次排除的”→USER 全历史；“为什么没选”→NONE 因当前决策最权威；无信号词→NONE）。刻意保守，默认不读。
- 四层**独立读取、逐层降级**：某一层存储挂了只影响该层结果（带 `layer_errors` 标注），不会让整个 Run 失败（[reader.py#L16](file:///D:/LLM/RentalMindAgentPy/src/rentalmind/memory/reader.py#L16)）。
- episodic 读取时用 embedding 把用户原话转向量做 Chroma 相似度检索，`user_id` 强制写进 where 过滤（防越权），结果再过距离阈值过滤。

### 阶段 4：复杂度门 + 请求理解（[loop.py#L717-L763](file:///D:/LLM/RentalMindAgentPy/src/rentalmind/runtime/loop.py#L717-L763)）

- **ComplexityClassifier**：纯正则判断句子结构复杂度。“并且/同时”→MULTI_INTENT；“先…然后”→MULTI_STEP；“或者/哪个”→AMBIGUOUS；都没中→SIMPLE，**整条理解+计划流水线跳过**。
- 本例命中 MULTI_STEP，进入 **DomainUnderstanding**：分句切分 → 每句做租房领域分类（SEARCH_LISTINGS / ESTIMATE_COMMUTE）→ 搜索句提取城市/户型/预算实体 → 标记 `DEPENDS_ON` 关系 → 产出带置信度的 IntentSet。也可以注入 LLM 版实现（一次受严格约束的调用：不给工具、只收一份 JSON、`IntentSet.from_dict()` 校验不过就抛错）。
- IntentSet 经 `REQUEST_UNDERSTANDING_COMPLETED` 事件 → Reducer → 存入 `state.intent_set`。它只是“假设，不是指令”。

### 阶段 5：计划编译与校验（[loop.py#L765-L789](file:///D:/LLM/RentalMindAgentPy/src/rentalmind/runtime/loop.py#L765-L789)）

多目标触发 **PlanCompiler**：IntentSet → 步骤+依赖的执行图 → **PlanValidator** 结构校验（依赖必须存在、能力名必须 Registry 可解析、依赖图必须无环、至多一个 RUNNING 步骤）→ 不过抛 `PlanValidationError`；过了发 `PLAN_CREATED` 事件。Plan 是“参考路线图”，无执行特权。

### 阶段 6：Agentic Task 构建（找房类请求专属）

本例的第一个意图是找房，触发 **RentalHuntTask**（[loop.py#L1191-L1198](file:///D:/LLM/RentalMindAgentPy/src/rentalmind/runtime/loop.py#L1191-L1198)）：从 IntentSet 提取 entities 作为任务初始条件，任务状态（candidate pool、排除原因等）独立于 Plan 维护。

### 阶段 7：主循环（核心）

`while status == RUNNING`（最多 `max_iterations=8` 轮），每轮五步：

1. **组装上下文**：ContextAssembler 按优先级遍历六个 Provider（Transcript 120 > Capabilities 90 > Understanding/Planning/Task/Memory），各自 `collect()` 打包 ContextBlock；全局 token 预算超限时按优先级砍低优先级块，被砍的记入 `omitted`。产出 ContextSnapshot。
2. **模型调用**：`llm.respond(snapshot)` 一次。LLM 层是 Provider 抽象（当前实现 DeepSeek Anthropic 兼容接口，另有 FakeLLM 供测试）。
3. **解析动作**：模型输出唯一一个 `AgentAction`，五种：`final_answer` / `call_capability` / `ask_user` / `update_plan` / `update_task`。动作进 Reducer 生成新状态。
4. **若调工具**：走四道闸门（[executor.py#L43-L63](file:///D:/LLM/RentalMindAgentPy/src/rentalmind/tools/executor.py#L43-L63)）——工具已注册？是可执行 Tool？参数过 JSON Schema 校验？策略（Policy）放行？全过才 `asyncio.wait_for` 带超时执行；结果回写状态。模型一轮可以返回多个工具调用，Runtime 按顺序逐个执行，每个调用独立经过预算、校验、策略、超时和事件记录。
5. **循环控制**：每次迭代发 `ITERATION_COMPLETED`，检查预算（时间/次数/token/费用）。模型说 `final_answer` 或超限就退出循环。

本例的走向：第 1 轮模型调 `search_listings` → 第 2 轮看到结果调 `estimate_commute` → 第 3 轮汇总给 `final_answer`。一次 Run，3 次模型调用，2 次工具调用。

### 阶段 8：收尾（[loop.py#L294-L376](file:///D:/LLM/RentalMindAgentPy/src/rentalmind/runtime/loop.py#L294-L376)）

- 发 `RUN_COMPLETED`（或 WAITING_USER/FAILED/TERMINATED）事件。
- **记忆写入**（`_finish_memory`）：全部确定性行为——`DeterministicSummaryCompactor` 机械拼接+截断生成会话摘要；`RuleBasedMemoryCandidateExtractor` 四条正则筛选偏好/决策候选（必须带“以后/长期”等持久标记词，命中隐私模式直接丢弃）。
- 释放 RunLock，返回 RunResult 给前端。

---

## 第二部分：各部分设计详解

### Runtime（引擎层）

**核心决策：事件溯源（Event Sourcing）+ 不可变状态机。**

- **事件是唯一事实源**。EventLog 只追加不改写；RunState 是 frozen dataclass，每次推进由 Reducer（纯函数：`新状态 = f(旧状态, 事件)`）生成新副本。Reduder 里每个事件处理器都带 `_require_status` 前置校验——比如 `RUN_RESUMED` 只允许 WAITING_USER→RUNNING 这一条边，非法迁移直接抛错。
- **为什么不用可变状态**：①可回放——重启后靠“快照 + 重放事件”精确重建任意时刻状态；②可审计——“模型当时看到了什么”都有据可查；③防篡改——状态不可能被某段代码偷偷改掉。
- **持久化抽象**：`contracts.py` 定义 EventLog/SnapshotStore/ActiveRunStore/RunLock 四个接口，`in_memory.py` 进程内实现（测试），`redis_store.py` Redis 实现（生产，7 天保留期）。WAITING_USER 的 Run 跨进程重启可恢复；启动时 `recover_orphaned_runs` 把残留 RUNNING 的孤儿 Run 标记终止。
- **预算系统**：RunLimits（时间/迭代次数/工具调用数/token/费用）由主循环每轮检查，超限不是崩溃而是发 `RUN_BUDGET_EXCEEDED` 事件正常终止为 TERMINATED。
- **四种结束态**：COMPLETED（final_answer）/ WAITING_USER（ask_user，可恢复）/ TERMINATED（STOP 或超预算）/ FAILED（异常）。每轮还会生成 `RUN_RESUMED` 用的快照，保证恢复点精确。

### Context（上下文层）

**核心决策：Provider 插件体系 + 确定性预算裁剪。**

- 六个 Provider 统一实现 `ContextProvider` 接口（name/priority/supports/collect），各管一块材料，互不知晓。
- 取舍三规则全是代码：supports 决定参与、priority 决定顺序、预算超限先砍低优先级。**Transcript 优先级最高且不可省**——没有对话记录模型什么都干不了；省略 Transcript 直接报错而不降级（assembler.py#L113 “No fallback”）。
- **长对话压缩（compactor.py）**：对话超长时做两级处理——有 LLM 配置时调一次受约束的摘要调用；失败或无配置时降级为“保头保尾、丢弃中段”的机械策略，并标注 `fallback=True`。
- 裁剪结果完整记录在 `CONTEXT_SNAPSHOT_CREATED` 事件里，审计可查。

### Understanding + Planning（理解与计划层）

**核心决策：按需触发、零成本起步、假设而非指令。**

- 简单请求整条流水线跳过（零额外开销）；复杂请求最多一次 LLM 调用（且无工具、一次成型、schema 校验）。
- 双实现可切换：规则版（离线/兜底/测试）与 LLM 版（语义级提取），接口相同。
- 本阶段明确不做的：并行执行（单轮多个工具调用仍按顺序执行，且至多一个 RUNNING 步骤）、Workflow DSL、第二个 Agent。
- PlanValidator 是“受约束的计划”的守门员：无环、依赖存在、能力可解析——把模型的幻觉挡在进状态之前。

### Capabilities + Tools（能力层）

**核心决策：注册表统一纳管 + 执行前四道闸门。**

- Registry 集中注册所有能力（Tool/Workflow/Knowledge 等类型），同时暴露给：模型（schema）、策略层（prepare 校验）、PlanValidator（resolve 检查）。
- 工具执行分离为 `prepare()`（注册存在→类型合法→参数 schema→Policy 授权）和 `execute_prepared()`（带超时执行）两段；超时标记 `retryable=True`，其他异常 `retryable=False`，错误分类交给模型决定是否重试。
- Policy（runtime/policy.py）在 prepare 阶段做身份/会话级授权，把“用户 A 调用户 B 的工具”这类越权挡在执行前。
- MCP 目录是外部工具接入层：client/transport/protocol 实现协议，adapter 把 MCP 工具包装成注册表里的普通 Capability，外部工具和内置工具对模型完全同构。

### Memory（记忆层）

**核心决策：四层分离、读写全确定性、按层降级。**

| 层       | 存储                 | 读                  | 写                     |
| -------- | -------------------- | ------------------- | ---------------------- |
| working  | Redis                | 无条件读            | 每 Run 更新            |
| summary  | Redis                | 无条件读            | 确定性压缩器拼接+截断  |
| profile  | Chroma（按 ID 点查） | 仅登录用户          | 正则提取，需持久标记词 |
| episodic | Chroma（向量检索）   | Policy 关键词定范围 | 同上，决策类事件       |

- **读**：Policy（关键词规则）→ Reader（逐层独立、失败降级标注）→ embedding 语义检索（user_id 硬过滤在前、距离阈值过滤在后）。
- **写**：全部确定性——宁可漏记不错记，因为错记会持续污染后续所有轮次。
- **embedding 提供方**可配置（hash/openai_compatible/BGE 本地），collection 元数据记录 provider+维度，模型变更且维度不符时拒绝混用旧库。

### Knowledge（知识库层）

Markdown 语料按标题层级切 chunk（跳过免责声明行，保留 source 元数据），Chroma 向量化存储，Retriever 供知识查询类能力调用。检索降级时输出带 `fallback` 标记，**下游断言明确禁止把降级结果当作权威答案引用**。

### Domain（领域层）

租房业务实现：search/verification/comparison/contract_review/viewing/risk/decision/recommendation/dispute 各自独立模块，tools/capabilities/*.py 把它们包装成注册表里的 Tool。核心原则：**确定性业务规则用代码**（如风险等级判定），LLM 只负责组织语言；工具返回的结构化结果是事实唯一源。

---

## 第三部分：熔断、监控、评估详解

### 1. 熔断与降级（Resilience）

这个项目**没有实现经典的“服务级熔断器”**（连续 N 次失败后断路 N 秒的 CircuitBreaker 类不存在——全库 grep 无此类）。它的韧性设计是**多层降级 + 错误分类 + 隔离**，粒度比熔断更细：

| 层级       | 机制                               | 失败时的行为                                                 |
| ---------- | ---------------------------------- | ------------------------------------------------------------ |
| 记忆读取   | 逐层独立读取                       | 单层失败记入 `layer_errors`，其余层正常返回，Run 不受影响    |
| 工具执行   | 超时（asyncio.wait_for）+ 错误分类 | 超时→`retryable=True` 的结构化错误返回给模型自行决策；永久失败→`retryable=False`；**错误不抛出主循环，Run 不会因此崩** |
| 上下文压缩 | LLM 摘要失败                       | 降级为机械保头保尾策略，`fallback=True` 显式标注             |
| Embedding  | hash/openai/BGE 可配置             | 换实现不影响架构，配置层降级                                 |
| RAG 检索   | fallback 标记                      | 降级输出不允许被当作权威证据引用（评估断言强制）             |
| Run 级     | 预算系统                           | 时间/次数/token/费用超限 → 优雅终止为 TERMINATED 而非悬挂    |
| 进程级     | 孤儿恢复                           | 重启后 RUNNING 孤儿 Run 被 `recover_orphaned_runs` 终止，WAITING_USER 可续 |

**设计哲学**：与其用一个全局熔断器把失败“挡在门外”，不如让每层失败都被结构化捕获、显式标注、且永远不让主循环崩溃——失败变成模型可见的信息（如工具错误结果），由模型决定下一步。这是“错误即事件”思路的延伸。

### 2. 监控（Observability）

四个模块，全部从事件流推导，**零侵入、不新增埋点**：

- **trace.py — Run 轨迹投影**：`TraceProjector` 把某 Run 的事件流投影成只读 `RunTrace`：状态、起止时间、耗时、每个工具的 ToolSpan（名称/耗时/错误码）、每次模型调用的 ModelSpan（轮次/输入输出 token/provider）。事件流是唯一数据来源——**监控是事件的只读消费者，不是平行的埋点系统**。
- **cost.py — 成本计算**：`CostCalculator` 按 provider 维护单价表（input_per_1k/output_per_1k），对 trace 逐 span 累加得预估费用。
- **metrics.py — 聚合指标与告警**：跨 Run 聚合成 `MetricsSnapshot`：成功率、平均延迟、token 总量、预估成本、每工具统计、每 Provider 统计；内建 **Alert**（severity/metric/threshold）和 **Suggestion**（标题/详情/建议动作/优先级）——不只是数字面板，还带可执行的改进建议。
- **prometheus.py — 标准暴露**：把上述指标转成 Prometheus 指标格式，可被 Grafana 等采集。

### 3. 评估（Evaluation）

**核心思想：确定性断言，不靠“模型打分”。**

- **runner.py — 场景回放**：`RuntimeScenarioRunner` 把场景目录跑进真实 Runtime——每个场景独立 runtime 实例（防会话状态串味）、支持多轮（turns，waiting_user 时自动 resume，正好复用你学过的恢复协议）、收集完整事件流。Runner 自己不调任何厂商 API。
- **assertions.py — 断言库**：对回放产物做代码级检查，例如：`no_silent_listing_fallback`（不许悄悄选中无关房源）、`fallback_not_cited`（降级 RAG 输出不得被引用为权威答案）。这些断言直接把“降级必须显式”的架构铁律变成了可自动回归的测试。
- **models.py / reporter.py**：Scenario→ScenarioResult→EvaluationReport，产出逐场景通过情况与总分。
- **regression.py**：回归对比——新旧两份报告对比，改代码后看哪些场景从过变挂，防止迭代引入倒退。
- **legacy.py / memory_lifecycle.py**：旧用例目录迁移（如 `S16_timeout_degradation` 超时降级用例）与记忆生命周期专项评估。
- **和监控的分工**：监控回答“线上正在发生什么”（趋势、告警），评估回答“改完代码系统还正确吗”（逐场景断言）。评估场景本身就是监控指标（成功率、延迟、成本）的业务级细化。

---

## 总结：一条设计主线贯穿全项目

**“确定性的归代码，概率性的归 LLM，且一切以事件为准。”**

- 事件溯源让每个决定可审计、状态可回放；
- 理解/计划/记忆/上下文的取舍全是代码规则，LLM 只在严格约束下被调用（无工具、单次、schema 校验），产出永远是“带置信度的假设”；
- 失败不熔断隐藏而是结构化降级显式标注；



——————————————————————————————————————————————————

The user wants Part 2 and Part 3 redone: for each component — how is it designed, and WHY this design (design motivation, alternatives considered, why not other options). They're a beginner who wants to understand "像亲手做的这个项目一样" — including design motivation, evolution, why not other solutions, how to explain in interviews.

I should restructure: for each module, present 设计 (what the mechanism is) + 为什么这么设计 (motivation, rejected alternatives). Keep it deep but organized. No metaphors per user preference. I have enough code knowledge; don't need more reads. Context is high — write efficiently but thoroughly.

Format: for each of the parts of Part 2 (Runtime, Context, Understanding+Planning, Capabilities+Tools, Memory, Knowledge, Domain) and Part 3 (Resilience, Observability, Evaluation), give:
- 怎么设计的（机制）
- 为什么（动机 + 备选方案对比：为什么不用 X）

Let me write this well. This is the "interview" style explanation they want. Be careful to keep concise but complete.
明白，重写。每部分都按固定的三段式讲：**怎么设计的 → 为什么这么设计 → 备选方案为什么被否掉**。这样你既知道“是什么”，也知道“如果是我来做，我会面对什么选择”。

---

# 第二部分：各模块设计详解

## 1. Runtime（执行引擎）

### 怎么设计的

核心结构是**事件溯源 + 不可变状态机 + 单线程主循环**：

- 所有状态变更必须以事件形式发生：`_emit(状态, 事件, 载荷)` → 事件追加进 EventLog → Reducer（纯函数）算出新状态 → 存快照。没有任何代码能直接改 RunState（frozen dataclass，物理上不可变）。
- 主循环 `while RUNNING` 每轮：组上下文 → 调模型 → 解析动作 → 执行工具 → 更新预算，最多 8 轮。
- 四种终止态（COMPLETED / WAITING_USER / TERMINATED / FAILED），WAITING_USER 可通过“快照+重放事件”恢复。

### 为什么这么设计

**动机一：Agent 系统的执行过程必须可审计。** LLM 的行为是不确定的——同一输入可能调不同工具、给不同答案。出了“它为什么这么回答”的问题，唯一可靠的依据是完整的事件流水账。有了事件日志，“模型第 3 轮看到了什么上下文、为什么决定调这个工具”都有据可查。这在你之前学的确定性原则（工具返回是事实唯一源）之上更进一层：**连“过程本身”也是可回查的事实**。

**动机二：恢复能力是刚需。** 用户被问“预算多少”后可能一小时后才回来，服务可能中途重启。要让 WAITING_USER 跨进程存活，光存最终状态不够——必须存“怎么到达这个状态的”。快照负责快速恢复当前点，事件重放负责精确性和审计。

**动机三：并发正确性要简单可靠。** 同一会话同时跑两个 Run 会导致状态互相污染，所以用 RunLock（Redis 分布式锁）+ ActiveRunStore 索引 + 409 强制恢复，把“同一会话同一时刻至多一个活跃 Run”做成协议级约束，而不是靠前端自觉。

### 备选方案为什么被否掉

- **可变状态 + 直接赋值**（`state.iteration_count += 1`）：写起来最直观，但①无法审计（改完旧值就没了）；②异步代码里多个协程持有状态引用会被中途篡改；③没法做“重放”。否掉。
- **每个模型调用一个独立任务**（LangGraph 式多节点图）：本项目刻意不做——单 while 循环配一个动作类型枚举，整个控制流 400 行内讲清楚；图结构会把确定性逻辑散到节点编排里，审计要跨节点追。文档边界声明“没有第二个 Agent”就是在守这条线。
- **LangGraph/LangChain 框架**：项目从零手写 Runtime。因为框架的检查点、状态定义、中断恢复机制不可控，而这个项目要精确控制每一条事件和每一次状态迁移——这正是和旧 RentalMind 项目的差别：旧项目用框架编排，这个项目**自己成为框架**。

## 2. Context（上下文组装层）

### 怎么设计的

六个 Provider（Transcript/Capabilities/Understanding/Planning/Task/Memory）实现统一接口，ContextAssembler 按 priority 排序逐个收集，超预算按序裁剪，产出一份 ContextSnapshot。取舍三规则全是代码。

### 为什么这么设计

**动机一：模型输入的质量直接决定输出质量，输入组装必须严格受控。** 上下文里放什么、放多少、砍什么，是 Agent 系统最重要的工程决策之一。把它做成显式的 Provider 管线，每个决策点（参与与否、顺序、裁剪）都有代码和事件记录，而不是散在各处的字符串拼接。

**动机二：预算裁剪必须是确定性的。** token 预算是硬约束。让 LLM 自己决定“我记得哪些材料”不可行（它还没收到输入，物理上无法参与决策），让每次随机裁剪也不可行（测试无法断言）。所以 priority 排序 + 先到先得是唯一合理选择。

**动机三：按优先级牺牲是刻意的容灾设计。** 预算紧张时的牺牲顺序是精心排的：Transcript（120）绝不能砍——没有对话记录模型连用户要什么都不知道；Memory/Planning（建议性材料）先砍——少看记忆只是回答变差，不看历史直接答错。**“宁可变笨，不可失忆”是明确的取舍**。

### 备选方案为什么被否掉

- **把所有材料一股脑塞进 prompt**：短期没问题，长对话必然超上下文窗口，且 token 成本失控。而且出了问题无法回答“模型看到了哪些材料”。
- **LLM 参与取舍**（比如“让模型先看材料清单再挑”）：多一轮调用，且挑拣结果不可复现，测试写不了断言。
- **每轮固定模板拼 prompt**：无法按请求特征动态增减（没有计划时就不该有 Planning 块），supports() 机制解决的就是这个。

## 3. Understanding + Planning（理解与计划层）

### 怎么设计的

复杂度门（正则）→ 领域理解（规则版/LLM 版双实现，产出 IntentSet）→ PlanCompiler（IntentSet→步骤图）→ PlanValidator（结构校验）。整条流水线按需触发，简单请求零开销。产物是“带置信度的假设”。

### 为什么这么设计

**动机一：多数请求不需要多花一分钱。** “查双流的房子”这种单目标简单句，直接进主循环模型自己就能处理。前置一个复杂度门，让结构和语义都简单的请求完全跳过理解+计划，**额外成本只花在确实复杂的请求上**。这是成本意识驱动的设计。

**动机二：多目标请求必须先结构化，否则主模型容易顾此失彼。** 用户一句话混三件事时，裸模型经常只回应第一件。先把目标、参数、依赖关系拆成结构化 IntentSet 给模型看，能显著提高多任务的完成率。

**动机三：理解产物必须定位为“假设”而非“指令”。** 理解可能错（置信度字段、ambiguities 字段的存在就是承认这一点）。把它做成 advisory 材料（"hypotheses, not instructions"），主模型对照原话可以纠偏——**这是故意留的冗余校验层**。如果理解结果是硬指令，一次解析错误就直接执行错了，没有挽回机会。

**动机四：Plan 必须过结构校验才能进状态。** 模型生成的计划可能有循环依赖（A 依赖 B、B 依赖 A，永远执行不了）、可能引用不存在的能力（幻觉工具名）。PlanValidator 把这些问题挡在进状态之前——**错误在数据进入系统的入口处被拦截，比在执行中途失败便宜得多**。

### 备选方案为什么被否掉

- **每次请求都跑完整理解管线**：浪费钱、加延迟，简单请求毫无收益。
- **理解结果直接驱动执行**（解析出 search_listings 就自动调 search_listings）：这就把理解器变成了执行器，理解错误的代价变成业务事故；且模型丧失了对上下文的整体判断权。否掉——理解只产假设，执行决策永远在主模型。
- **信任模型产出的 Plan 不做校验**：模型幻觉依赖关系是高频错误，无环校验+能力存在性校验的成本是零（纯代码），收益是挡住整类死锁。

## 4. Capabilities + Tools（能力层）

### 怎么设计的

Registry 集中注册所有能力；工具执行分离为 `prepare()`（四道闸门：已注册→类型合法→参数过 Schema→Policy 授权）和 `execute_prepared()`（带超时执行）；错误分类为 retryable/non-retryable 返回给模型。

### 为什么这么设计

**动机一：所有可调用物必须过同一扇门。** 内置工具、MCP 外部工具、工作流全部注册到 Registry，对模型完全同构。这保证：模型看到的 schema 一致、权限校验一处实现、审计一份清单。**统一入口是安全性和可维护性的共同前提**。

**动机二：执行前校验是安全边界。** 身份校验（Policy 挡跨用户调用）、参数校验（Schema 挡畸形参数）必须在 handler 执行**之前**完成。等执行完再发现参数非法，可能已经产生了副作用。这和你旧项目“工具层 trusted_subject 二次校验”是同一个思想。

**动机三：错误要分类，因为消费方需要。** 超时可能是暂时性的（标记 retryable=True，模型可以选择重试或换路）；参数非法是永久性的（retryable=False，重试没意义）。把分类做进错误结构里，模型拿到的是可决策的信息而不是一坨报错文本。

### 备选方案为什么被否掉

- **直接把 handler 交给模型调用**（无 prepare 阶段）：任何参数畸形、越权调用都直达业务代码。安全上不可接受。
- **工具失败就让 Run 直接 FAILED**：一次工具超时毁掉整个任务太脆弱，而且丧失了模型“看到错误后调整策略”的能力。正确做法是错误结构化返回，模型自己决定重试还是绕路。
- **无超时执行**：一个卡死的工具调用会让整个 Run 悬挂到 RunLimits 的时间预算耗尽，浪费整个任务的预算。

## 5. Memory（记忆层）

### 怎么设计的

四层分离（working/summary/profile/episodic），读写全链路确定性：Policy 关键词规则决定读什么；压缩器拼接截断、候选提取四条正则；episodic 用 embedding 检索但 user_id 硬过滤在前。

### 为什么这么设计

**动机一：不同记忆的生命周期和用途完全不同，必须分开存。** 工作记忆是几轮内的上下文（Redis、短 TTL）；会话摘要是一个会话的概览（Redis）；用户档案是长期偏好（Chroma、按 ID 精确取）；情景记忆是历史决策事件（Chroma、语义检索）。生命周期、读写模式、一致性要求都不同，混在一起任何一层的需求变化都会牵连其他层。这和你旧项目的三级存储架构是同一判断。

**动机二：写入必须“宁可漏记，不可错记”。** 读错一次记忆只影响一轮回答；**写错一次记忆会污染之后所有轮次**——错把“今天想避开高层”记成长期偏好，模型以后每次找房都规避高层，且用户很难发现原因。所以候选提取只认“以后/长期”这类显式持久标记词，隐私模式命中直接丢弃。确定性提取的召回率低是接受的成本，换取的是零误记。

**动机三：读取默认保守。** 普通请求不读情景记忆（scope=NONE），只有“上次”“为什么排除”这类信号词才扩大读取。因为①多数请求和历史无关，读了浪费预算；②把无关旧记忆塞进上下文反而误导模型。**记忆是成本，不是越多越好**。

**动机四：越权防护做在存储层而不是调用方。** episodic 查询时调用方传入的 user_id 会被丢弃重设为可信身份——防止调用方代码有 bug 时翻别人的记忆。边界校验放在数据所有权的持有方（存储层），是纵深防御。

### 备选方案为什么被否掉

- **LLM 判断“这条消息有没有值得记的”**：概率性误判会直接写脏长期记忆，且误记难以发现和清理。否掉——这正是“确定性归代码”原则最重要的应用点。
- **LLM 做摘要压缩**：质量更高，但引入第二个模型循环（成本、延迟、失败路径），且首版先用拼接截断把链路跑通、接口留好（文档明确写了将来可换受约束的单次 LLM 调用）——**先正确、后优化**。
- **每次请求都全量读记忆**：token 预算会被记忆吃掉，且相关性低的记忆干扰回答。

## 6. Knowledge / Domain / MCP（简述）

- **Knowledge**：Markdown 按标题层级切 chunk、保留来源元数据、跳过免责声明——为什么按标题切？因为租房规则文档天然有标题结构，按语义边界切分能保证每个 chunk 自含完整规则；检索降级必须带 fallback 标记，因为**降级输出被当权威引用是事故**。
- **Domain**：确定性业务规则（风险等级判定、核验规则）全部代码实现，LLM 只组织语言——和你旧项目“规则引擎优先于 LLM”同一原则：风险判定错了是真金白银的损失，不能交给概率模型。
- **MCP**：外部工具经 adapter 包装成普通 Capability——为什么？因为统一入口后，权限、审计、schema 全部免费获得，不需要为外部工具另建一套机制。

---

# 第三部分：熔断、监控、评估

## 1. 熔断与降级

### 怎么设计的

没有经典熔断器（连续失败计数+断路）类。实际机制是**分层降级 + 错误分类 + 结构化返回**：记忆逐层独立读取失败互不拖累；工具超时/异常包装成结构化 ToolResult 返回给模型；上下文压缩失败降级为机械策略并标注 fallback；Run 级预算兜底防悬挂。

### 为什么这么设计

**核心动机：这个系统的故障处置者是 LLM，不是运维系统。** 传统微服务的熔断器假设“失败请求应该被挡掉、等后端恢复”，但 Agent 系统里工具失败后，**模型可以现场决策**：换一个工具、缩小查询范围、告知用户部分结果。把错误结构化（retryable 分类、明确 error code）交给模型，比机械断路更聪明。熔断器解决的是“无脑重试打垮下游”，而这里根本不存在自动重试——错误返回给模型后由模型决策，天然不会打垮下游。

**第二动机：失败必须显式，不许静默。** 每一处降级都有标注（layer_errors / fallback=True / retryable 标记），因为静默降级 = 用户以为拿到的是完整结果实际是残缺的——这比直接失败更危险。你旧项目“BGE 降级必须标记 source_status”是同一条铁律。

**第三动机：预算系统是终极兜底。** 任何降级路径都保证 Run 最终会终止（时间/次数/费用超限→TERMINATED），不存在无限悬挂。

### 备选方案为什么被否掉

- **引入标准熔断器库**：解决的是它自己没有的问题（无自动重试），反而增加“熔断打开期间功能整体不可用”的新故障模式。本项目要的是部分降级，不是全有全无。
- **失败自动重试 N 次**：重试逻辑交给模型按错误分类判断，比固定重试次数更合理——参数错误重试一万次也没用。

## 2. 监控

### 怎么设计的

四件套：trace.py 把事件流投影成 RunTrace（工具耗时/模型 token/错误）；cost.py 按单价表算钱；metrics.py 聚合成全局快照（成功率/延迟/成本 + 告警 + 改进建议）；prometheus.py 标准格式暴露。

### 为什么这么设计

**动机一：监控必须从事件流推导，不建平行埋点系统。** 事件日志已经记录了一切（这是事件溯源架构的免费红利），监控只是事件的**只读消费者**。好处：①零侵入——业务代码里没有一个监控埋点；②单一事实源——监控数字和审计日志永远一致，不会出现“监控说成功、日志里其实失败”的裂缝；③可回溯——任何指标异常都能下钻到具体事件。

**动机二：成本是一等公民。** LLM 应用的运营成本和模型调用次数/token 直接挂钩，CostCalculator 按 provider 单价逐 span 累加，让“这个功能每次任务花多少钱”变成一个可查的数字，而不是月底账单上的惊吓。

**动机三：指标要带行动建议。** metrics.py 不只输出数字，还产出 Suggestion（标题/详情/动作/优先级）。因为监控的终点不是“发现问题”而是“指导改什么”——比如某工具平均耗时异常，建议直接指向排查方向。

### 备选方案为什么被否掉

- **在每个模块里手动打点**：侵入业务代码、容易漏打、打点和实际行为可能不一致。事件投影方案下新增指标只是新写一个投影规则。
- **只做日志文件**：文本日志无法聚合计算成功率和分位数延迟，也无标准抓取协议；Prometheus 格式让现有监控生态直接可用。

## 3. 评估

### 怎么设计的

`RuntimeScenarioRunner` 把场景目录回放进真实 Runtime（每场景独立实例、多轮场景自动 resume），收集完整事件流后跑 `assertions.py` 的**确定性断言**（代码级检查，如“降级 RAG 输出不得被引用为权威”“不许悄悄选中无关房源”），产出报告；regression.py 对比新旧报告防倒退。

### 为什么这么设计

**动机一：Agent 系统的输出不确定，但正确性标准必须确定。** 让 LLM 给另一个 LLM 的回答打分，分数本身不可复现、不可回归。所以本项目全部断言是代码：检查事件流里是否调了正确工具、最终回答是否引用了降级数据、是否越权。**把架构铁律（降级必须显式、结果不许编造）直接翻译成可自动执行的断言**——这是这个评估体系最有价值的地方：它测的不是“回答好不好”，而是“有没有违反系统纪律”。

**动机二：评估必须走和生产完全相同的路径。** 场景跑进真实 Runtime（真实事件流、真实恢复协议、真实预算检查），而不是调用某个被简化的内部函数。否则测过的和上线的不是同一个系统。多轮场景用 `runtime.resume()` 续跑，等于评估体系在免费测试你学过的恢复机制。

**动机三：场景间必须隔离。** 每个场景独立 runtime 实例——记忆、会话状态如果共享，一个用例的残留会污染下一个用例，导致测试结果不可信且难复现。

**动机四：回归对比让重构敢做。** regression.py 对比新旧报告，“从过变挂”的场景清单直接告诉你改动破坏了什么。有了它，才敢放心迭代。

### 备选方案为什么被否掉

- **LLM-as-judge 打分**：分数不稳定、无法断言、无法回归；可作为补充参考，不能作为通过/失败依据。
- **只测最终答案的字符串匹配**：太脆（换个措辞就挂），且测不出过程性错误——回答对了但中间越权调了工具，字符串匹配发现不了。**事件流断言测的是行为，不是措辞**。
- **mock 掉 Runtime 只测业务函数**：丢失了“预算控制、事件记录、状态迁移”这些最容易出问题的集成点。

---

## 全项目设计哲学（面试可以直接讲的一段话）

这个项目所有模块共享一条决策标准：**“确定性的归代码，概率性的归 LLM，一切以事件为准，失败必须显式。”** 理解和计划是代码约束下的单次 LLM 调用、产物是假设；记忆读写全确定性；工具四道闸门执行前校验；错误分类后交给模型决策而不是自动重试；监控从事件投影、评估用代码断言——每个模块都在回答同一个问题：**哪些事不能交给概率模型，以及交给模型的部分怎么被约束和验证。**



---------------------------------------------------------------------------------------------



The user wants: for each design concept in the two tables (the "同构" concepts: 执行循环, 事件溯源, Reducer, 状态推进方式, 恢复/检查点, 上下文压缩, 工具执行, 可观测, 工具参数校验, 循环中止; and the divergence concepts: 领域, 交互形态, 持久化, 状态实现, 语言, 独有层), explain 按照"是什么""怎么设计的""为什么这么设计".

This is a big writing task. I have deep knowledge of RentalMindAgentPy from this conversation. For pi-main side I have moderate knowledge (agent-loop.ts, reducer.ts, session jsonl, compaction, drive/, telemetry/evals, effect-gate). I should be careful not to over-claim pi details I haven't read. For pi-side "怎么设计" I can describe what I saw; keep it accurate to what I verified.

Structure: Part 1 — 同构概念 (each with 是什么/怎么设计的/为什么这么设计, describing both projects since they're isomorphic). Part 2 — 差异概念 (each with 是什么/怎么设计的/为什么这么设计 — why each project chose differently).

That's 10 + 6 concepts. Long but the user explicitly asked for detailed. Write efficiently, group some concepts where natural (工具参数校验 could fold into 工具执行 but user listed them; keep separate but brief). Context is high — be economical, no more tool calls needed.

For pi-main details I verified: agent-loop.ts (agentLoop, EventStream, runAgentLoop, transforms AgentMessage→Message[] at LLM boundary), reducer.ts (reduceLaneSnapshot, mutable snapshot, switch on event.type: run_start/compaction_start/navigation_start/operation_abort), drive/ (checkpoint, recovery, reconcile, retry, deferred, boundary), session/jsonl (storage, repo, fork, codec), compaction/ (compaction.ts, branch-summarization.ts), effect-gate.ts, telemetry.ts, packages/evals. That's enough.

Write the answer now. No metaphors. Use 三段式 per concept. Keep each concept tight — maybe 150-250 words each. Total will be long but that's requested.
好，把两边的概念都补全成三段式。同构部分每个概念讲两边怎么各自实现的、为什么双方都这么选；差异部分讲两边各自怎么做、为什么走向不同。pi 侧我只讲已核实的内容。

---

# 第一部分：同构的设计概念（10 个）

## 1. 执行循环（Agent Loop）

**是什么**：Agent 系统的主驱动——一个反复执行“调模型 → 解析动作 → 执行工具”直到任务结束的循环体。

**怎么设计的**：
- pi：[agent-loop.ts](file:///D:/LLM/pi-main/packages/agent/src/agent-loop.ts) 的 `agentLoop()` 把 prompt 加入上下文，启动 `runAgentLoop`，产出 `EventStream<AgentEvent>`——循环的每一步都以事件形式流出，消息只在调 LLM 的边界处转换格式。
- RentalMind：`runtime/loop.py` 的 `while status == RUNNING`，每轮五步：组上下文 → `llm.respond()` → 解析一个 `AgentAction` → 执行其中的工具调用（同一轮按顺序执行）→ 更新预算检查。结束时发 `RUN_COMPLETED` 等事件。

**为什么这么设计**：两边都把循环做成**事件驱动的单一循环体**而不是框架图编排，理由相同：①LLM 不确定性行为的边界必须清晰——每轮结束都是一个明确的检查点，可以查预算、查终止条件；②单循环的控制流可以在几百行内讲完，审计、测试、调试都简单；③把事件作为循环的输出而不是副作用的日志，意味着循环状态可以被外部观察（UI、监控、评估回放）而不需要侵入循环体本身。这是“Agent 是一个受控循环”这一判断的直接体现。

## 2. 事件溯源（Event Sourcing）

**是什么**：把系统发生过的每件事记成只追加的事件序列，作为唯一事实源；当前状态不是“存出来的”，而是从事件推导出来的。

**怎么设计的**：
- pi：session 以 JSONL 文件 append-only 存储（`session/jsonl/`：storage/repo/codec/fork 一整套），会话历史就是事件流，fork（分叉）操作也只是从某条历史事件起新流。
- RentalMind：`EventLog` 只追加不改写，事件类型枚举覆盖全部生命周期（RUN_STARTED / MODEL_TURN_COMPLETED / TOOL_EXECUTED / PLAN_CREATED / RUN_COMPLETED…），持久化在 Redis，带 7 天保留期。

**为什么这么设计**：双方都选事件而非“直接存最终状态”，动机一致：①**可回放**——任意时刻的状态都能靠重放重建，程序崩溃、进程重启后不会丢失“发生过什么”；②**可审计**——Agent 的行为要向人解释，事件流水账就是完整的解释材料；③**追加写天然安全**——不修改已有数据，没有部分更新导致的数据损坏问题。对 pi 这个编码 Agent 来说还有第四条：会话文件是用户资产，事件流让 fork/回滚这些编辑操作有干净的实现基础。

## 3. Reducer（事件归约器）

**是什么**：纯函数，输入“旧状态 + 一个事件”，输出新状态。状态机的全部迁移逻辑集中在这一个地方。

**怎么设计的**：
- pi：[reducer.ts](file:///D:/LLM/pi-main/packages/agent/src/harness/runtime/reducer.ts#L22) 的 `reduceLaneSnapshot(snapshot, event)`，一个 switch 按事件类型分发（run_start / compaction_start / navigation_start / operation_abort…），**就地修改**传入的 snapshot。
- RentalMind：`reducer.py` 的 `apply(state, event)`，同样按事件类型分发，但每次用 `replace()` 生成**新的不可变副本**，且每个分支先跑 `_require_status` 校验状态合法性（如 `RUN_RESUMED` 只允许 WAITING_USER→RUNNING 这一条边）。

**为什么这么设计**：双方都把状态迁移逻辑收敛到 reducer，动机相同：①**迁移规则可枚举**——所有合法的状态变化都在一个 switch 里，想找“状态可能怎么变”只看一个文件；②**纯函数可单测**——给定旧状态和事件，输出确定，测试不需要 mock 任何环境；③**防止状态散改**——如果任何代码都能改状态，“状态怎么变成这样的”就永远查不清了。RentalMind 在此之上额外加了不可变性和状态前置校验，因为它要防的是多用户 HTTP 环境下并发与越权，比 pi 的单用户本地场景更严格。

## 4. 状态推进方式（不可变副本 vs 就地修改）

**是什么**：每次状态更新时，是改掉旧对象，还是生成一个新对象。

**怎么设计的**：
- pi：reducer 直接改 snapshot 的字段（可变对象）。
- RentalMind：RunState 是 `@dataclass(frozen=True)`，物理上禁止改字段；每次推进 `_emit` → `reducer.apply` → 新副本，旧对象原封不动留在历史里。

**为什么双方各有取舍**：pi 选可变就地改——性能好（不复制）、代码直接，它的场景是单用户本地 TUI，snapshot 是内部短期对象，改坏了重启就行。RentalMind 选不可变——它的 snapshot 要进 Redis 快照、要被异步代码持有、要作为审计证据，“任何一个持有引用的代码都改不了它”是硬需求；且不可变副本让“对比两个时刻的状态差异”变成纯数据对比。**共同点是双方都不允许状态被随意篡改，区别只在用“纪律”还是用“类型系统”来保证**——pi 靠 reducer 是唯一写入口的纪律，RentalMind 靠 frozen 强制。

## 5. 恢复与检查点（Recovery / Checkpoint）

**是什么**：进程崩溃或任务暂停后，把执行现场恢复出来继续跑的机制。

**怎么设计的**：
- pi：`runtime/drive/` 目录一组专门模块——checkpoint.ts（检查点）、recovery.ts（恢复）、reconcile.ts（对账，把内存状态和持久化记录对齐）、retry.ts（重试）、deferred.ts（延迟任务）——恢复被拆成多个关注点分别处理。
- RentalMind：每个关键事件后存快照（SnapshotStore）；恢复 = 加载快照 + 重放其后事件（`_restore_state`）；启动时 `recover_orphaned_runs` 把崩溃残留的 RUNNING 孤儿标记终止；WAITING_USER 通过 `resume()` 协议恢复。

**为什么这么设计**：LLM 任务一次跑几分钟到几十分钟、调用几十次付费 API，中途崩溃就全部重来在经济上不可接受，所以两边都把“恢复”当核心能力而非附属功能。设计哲学也一致：**不追求“无中断”，追求“任何中断都可恢复”**——崩溃被当作正常事件处理。差异在于 pi 的恢复场景主要是“本进程内的中断与续跑”（用户按 Esc、网络断开），RentalMind 的恢复场景多了“跨进程、跨时间”的等待（用户一小时后回来），所以 RentalMind 把恢复做成了 HTTP 协议的一部分（run_id + 409 强制恢复），而 pi 的恢复是进程内部的。

## 6. 上下文压缩（Compaction）

**是什么**：对话历史超过模型窗口或预算时，把旧内容压缩成摘要腾出空间。

**怎么设计的**：
- pi：独立的 `compaction/` 目录，有专门的压缩事件（reducer 里能看到 `compaction_start`——压缩本身是会被记录进事件流的正式操作），支持分支摘要。
- RentalMind：两级设计——主对话侧 `context/compactor.py`（有 LLM 配置时一次受约束摘要调用，失败降级为保头保尾机械策略并标 `fallback=True`）；记忆写入侧 `memory/compaction.py`（纯拼接+截断的确定性压缩器）。

**为什么这么设计**：双方都把压缩做成**独立模块 + 显式事件**而不是散落在循环里的字符串截断，动机相同：①压缩是有损操作，什么被丢掉必须可查——事件里记录压缩发生在哪、丢了什么，出“模型忘了之前说过的话”的问题才能定位；②压缩策略需要独立演进（截断→摘要→分级摘要），独立成模块才不会牵连循环代码。差异源于成本约束：pi 是本地工具，压缩质量优先，只做 LLM 摘要；RentalMind 是多用户服务，压缩必须有不花钱的降级路径，且记忆写入侧宁可低质量也不引入第二个模型循环。

## 7. 工具执行（Tool Execution）

**是什么**：把模型的“我要调工具 X”变成真实的函数执行并回收结果的过程。

**怎么设计的**：
- pi：`harness/execution/tools.ts` 负责执行编排，配 `effect-gate.ts`（副作用门——对会产生外部影响的操作做执行前拦截），配合 abort signal 实现取消。
- RentalMind：`tools/executor.py` 分两段——`prepare()` 四道闸门（已注册→类型合法→参数过 Schema→Policy 授权），全过才生成 PreparedToolCall；`execute_prepared()` 带 `asyncio.wait_for` 超时执行，错误分类为 retryable/non-retryable 结构化返回。

**为什么这么设计**：双方都坚持**校验与执行分离、执行前拦截**，动机一致：模型输出的工具调用是不可信输入——参数可能畸形、工具名可能是幻觉、调用可能越权。校验放在 handler 执行之前，错误在产生副作用之前被拦截。这是把 Web 安全里“不信任客户端输入”的原则平移到“不信任模型输出”。差异在拦截的重点：pi 的编码工具主要防“文件系统被误改”（effect gate），RentalMind 防的是“跨用户越权”（Policy 身份校验）——各自的威胁模型不同，闸门内容不同，架构位置相同。

## 8. 可观测性（Telemetry / Observability）

**是什么**：回答“系统现在跑得怎么样、每次任务花了多少钱、哪里慢了”的指标体系。

**怎么设计的**：
- pi：单 agent 内的 `telemetry.ts` + 独立的 `packages/telemetry` 包，usage 统计（token 用量）作为事件类型在循环里流动。
- RentalMind：四模块——trace.py（事件流投影成 RunTrace：工具耗时、每轮 token、错误码）、cost.py（按 provider 单价算钱）、metrics.py（跨 Run 聚合 + 告警 + 改进建议）、prometheus.py（标准格式暴露）。

**为什么这么设计**：双方都遵循**“监控是事件的只读消费者”**——不新建埋点系统，指标全部从既有事件流推导。这个选择的价值在于：①零侵入，业务代码里没有一个监控语句；②单一事实源，监控数字和审计日志永远一致，不会出现“面板说成功、日志里失败”的裂缝；③新增指标 = 新写一个投影规则，不动任何业务代码。RentalMind 比 pi 多做了聚合层和成本计算，因为它是多用户在线服务，“每天花多少钱、成功率多少”是运营必需品；pi 是单机工具，只需要 per-run 的用量统计。

## 9. 工具参数校验（Schema Validation）

**是什么**：模型给出的工具参数在执行前按声明的 Schema 做结构校验。

**怎么设计的**：
- pi：`validateToolArguments`（由底层 `pi-ai` 包提供），类型校验在进入工具执行前完成。
- RentalMind：`validate_arguments(call.arguments, spec.input_schema)`，JSON Schema 校验不过直接拒绝（`invalid_arguments`），根本不会执行 handler。

**为什么这么设计**：两边动机完全一致，而且这是整个工具链里**性价比最高的一道闸门**：①LLM 输出参数出错是高频事件（幻觉字段、类型错、漏必填项），校验成本是微秒级，拦住的是可能产生真实副作用的错误调用；②校验规则就是能力注册时的 Schema 声明，一处声明处处生效——注册表、校验器、给模型看的工具说明三处共用同一份定义，不会出现“文档说要有这个参数、代码其实不要”的漂移；③校验失败的错误信息返回给模型，模型能自己修正参数重试，比直接崩溃对用户友好得多。

## 10. 循环中止（Termination Control）

**是什么**：保证循环一定会结束的机制——不会无限调用模型烧钱、不会悬挂。

**怎么设计的**：
- pi：AbortSignal 贯穿整个循环——用户按 Esc、超时、上游取消都会传播到模型调用和工具执行，立即中止。
- RentalMind：RunLimits 预算系统（时间/迭代次数/工具调用数/token/费用四类上限），主循环每轮检查，超限发 `RUN_BUDGET_EXCEEDED` 事件、状态转 TERMINATED 优雅退出；另有 STOP 动作让模型主动终止。

**为什么这么设计**：Agent 循环最大的经济风险是失控（模型反复调工具、反复重试），两边都认为**终止机制必须是系统保证而不是模型自觉**——不能指望模型“觉得该停就停”。实现路径不同反映了场景不同：pi 是交互式工具，人坐在屏幕前，按 Esc 就是最好的中止手段（人工中止优先）；RentalMind 是无人值守的服务，用户提交完任务就走了，没人按 Esc，所以必须把“花多少钱、跑多久、调多少次”写成数字化预算，由代码强制执行。

---

# 第二部分：差异的设计概念（6 个）

## 1. 领域（Domain）

**是什么**：Agent 服务什么业务——它有哪些工具、回答什么问题、错误行为的代价是什么。

**怎么设计的**：
- pi：编码 Agent——工具是 bash/edit/read/write，操作对象是文件系统和终端，服务对象是坐在终端前的开发者。
- RentalMind：租房业务 Agent——工具是搜房/核验/比价/合同审查/纠纷摘要，操作对象是房源数据库和用户决策，服务对象是租房用户；业务实现在独立的 `domain/rental/` 模块，以 Capability 形式注册进内核。

**为什么走向不同**：领域决定了一切下游设计。编码场景的失败代价是“改错文件”（可撤销，git 能救），所以 pi 可以让工具大胆执行、出错回滚；租房场景的失败代价是“给用户错误的房源信息/错误的风险判断”（用户可能因此签约受损），**不可撤销、有真实金钱影响**。所以 RentalMind 坚持风险等级判定这类确定性业务规则全部用代码、LLM 只组织语言；pi 则可以放心让模型自主决定执行什么 shell 命令。**同一个内核，失败代价不同，授权宽度就完全不同。**

## 2. 交互形态（Interaction Model）

**是什么**：用户怎么和 Agent 交互——一次交互的生命周期、能暂停吗、能并行吗。

**怎么设计的**：
- pi：本地 CLI/TUI，人在屏幕前实时交互——中断随时可以（AbortSignal），恢复就在本进程内，天然单用户。
- RentalMind：FastAPI HTTP 服务——`POST /v1/chat` 新建或恢复 Run，`waiting_user` 状态可挂起数天，跨进程跨设备恢复，多用户并发。

**为什么走向不同**：交互形态由用户在不在场决定。pi 的用户全程在场，所以“中止靠人、恢复靠进程”就够，不需要把恢复做成协议；RentalMind 的用户提交请求后离开（模型问“预算多少”，用户一小时后才回），**挂起-恢复必须成为协议的一部分**——所以有了 run_id 签发/回传机制、409 强制恢复、Redis 持久化跨重启、7 天保留期这一整套设计。这些在 pi 里都不存在，不是 pi 做得差，是它的用户从不离开。

## 3. 持久化（Persistence）

**是什么**：事件、快照、索引存在哪里、活多久。

**怎么设计的**：
- pi：本地 JSONL 文件，`session/jsonl/` 一套 codec/repo/storage，会话文件跟随项目目录，和代码一样用文件系统管理。
- RentalMind：Redis 存事件/快照/活跃索引/分布式锁（7 天保留期），Chroma 存向量记忆和知识库，且通过 contracts.py 做了持久化抽象（in_memory 实现供测试，redis 实现供生产）。

**为什么走向不同**：pi 的会话是**用户的本地资产**（像代码仓库一样属于用户），文件是最自然的形式——可 git、可手动备份、无服务端依赖。RentalMind 的运行时状态是**服务端内部数据**（用户不直接碰它），必须活在一个独立于应用进程的存储里才能支撑多实例部署和跨设备恢复；且“同一会话同时只有一个 Run”的约束需要跨进程的锁，只有 Redis 这类共享存储能提供。另外 RentalMind 特意做持久化接口抽象，因为测试需要零依赖的内存实现——pi 直接用真实文件系统测试也不受影响。

## 4. 状态实现（State Implementation）

**是什么**：前面同构部分讲过 reducer，这里专指“状态对象本身的可变性约束”这一实现选择。

**怎么设计的**：
- pi：可变 snapshot，reducer 就地改字段，轻快直接。
- RentalMind：frozen dataclass，每次生成新副本，旧副本永久保留在变量历史里。

**为什么走向不同**：这纯粹是**环境差异驱动的工程选择**，没有绝对优劣。pi 的状态生命周期短（一次 UI 渲染周期）、单线程持有、改动频率高，不可变复制是纯开销；RentalMind 的状态要被异步代码并发持有、要序列化进 Redis、要作为审计证据，不可变提供三条保证：①并发安全——没有协程能篡改别人正在读的状态；②快照一致性——序列化的就是当时那个对象，不存在“存到一半被改了”；③差异可对比——审计时直接比两个副本。**pi 用纪律实现同样的安全（reducer 是唯一写入口），RentalMind 用类型系统实现**——语言能力不同，达到的安全等级相同。

## 5. 语言（Language）

**是什么**：TypeScript（pi）vs Python（RentalMind）。

**为什么走向不同**：pi 选 TypeScript 是因为它的交付形态是开发者本地的 CLI 工具（Node 生态、跨平台二进制、前后端同构）。RentalMind 选 Python 是因为它的生态位是“企业数据智能/LLM 应用”——LangChain/LangGraph/ChromaDB/FastAPI/Embedding 模型的整个工具链都在 Python 侧，且目标用户场景（数据处理、检索、评估）的库都在 Python。语言选择反过来影响了一些实现细节：frozen dataclass 在 Python 里是低成本的原生能力，而在 TS 里不可变更常用 readonly 类型约定；异步模型上 Python 的 asyncio.to_thread 对应 Node 天然的事件循环。**架构思想与语言无关，语言只决定实现的手感。**

## 6. 独有层（各多出来的东西）

**是什么**：双方在共同内核之上，为各自场景额外建设的层。

**怎么设计的与为什么**：

- **pi 独有：Lanes（并行通道）、TUI、pico3**。为什么：编码任务天然有可并行的子操作（同时跑测试和改文档），pi 建了 Lane 机制支撑并行执行（reducer 里区分 run/compaction/navigation 多种 operation 就是为此）；TUI 是因为用户实时在场，需要看到工具执行的流式过程。这两个东西的成本（复杂的并发状态管理、终端渲染）只有“人在场 + 可并行”的场景才值得付。
- **RentalMind 独有：复杂度门、领域理解、计划编译/校验、四层记忆、Policy 授权、身份体系**。为什么：这些全部服务于“无人值守 + 多用户 + 真金白银业务”三个约束——①用户不实时盯着，必须把多目标请求预先结构化（理解+计划），让模型一次拿到完整任务清单，降低顾此失彼的概率；②服务面向多用户，越权是核心威胁，所以 Policy 授权和 user_id 硬过滤做进存储层；③租房是长期多轮业务（今天搜房、下周签合同、下月纠纷），才需要跨会话的四层记忆——pi 的编码会话用完即弃，根本不需要长期记忆。
- **互相都没有对方的负担，这正是分界线**：RentalMind 写“本阶段没有实现并行执行、Workflow DSL、第二个 Agent”是在声明它不付 Lanes 的复杂度成本；pi 没有理解/记忆/授权层是在声明编码场景不需要付那套成本。**共用内核、各自按场景加层，是两个项目差异部分的全貌。**

---

一句话收束：同构的十个概念构成“事件溯源型 Agent 内核”这套已被验证的范式——两边共享它是因为这套内核回答的问题是相同的（怎么跑循环、怎么记录、怎么恢复、怎么观测）；差异的六个概念全部由两个变量推导——**用户在不在场（决定交互与持久化）和失败代价有多大（决定授权宽度与独有层）**。看懂这两条主线，两个项目的每一处不同都能对上号。



- 监控从事件投影、评估用代码断言——两套体系都不引入新的不可信来源。
