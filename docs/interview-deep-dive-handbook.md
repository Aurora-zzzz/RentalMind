# RentalMindAgentPy 面试深挖手册

审查日期：2026-10-28。面向 Agent 开发工程师，也可作为技术型 AI 产品经理的项目理解材料。

本文依据当前工作区源码、配置和已保存的实验报告编写。本次只新增说明文档，没有运行付费模型，没有重跑历史实验，没有修改业务实现。部分评测代码和报告尚未提交 Git，因此“当前实现”指工作区内容，不保证仅检出当前 HEAD 就能复现全部材料。

阅读方法：先读第 1～4 节，建立项目全貌；再掌握第 5～18 节的核心设计；最后用第 19～23 节的数据、追问和方法论练习表达。这里覆盖的是本项目常见追问，不能保证覆盖任何面试官 90% 的问题。

## 1. 项目到底解决什么问题

租房决策包含多个相互关联的任务：找候选房源、按预算和偏好筛选、比较取舍、检查风险、审查合同、记录排除原因，以及在下一次会话中继续讨论。单轮聊天很容易在这些步骤之间丢失约束、遗漏任务，或把缺少依据的信息说成事实。

本项目的工程目标是把这些任务放进一个可控制、可追溯的 Agent 执行流程：模型决定下一步做什么，Runtime 管理状态、工具、预算和结束条件，确定性领域代码处理可以明确计算的规则。

实际交付包括：Python Runtime、DeepSeek 适配、租房工具、按需规划、上下文压缩、四层 Memory、知识 RAG、受约束租房任务、可选高德 MCP、HTTP 服务、轻量前端，以及真实模型策略实验和回答质量评测。

当前是个人工程项目。房源来自演示数据和历史快照，公开网页证据 Provider 默认没有真实搜索服务，身份由请求提供，没有商业上线、真实用户转化率或租房成交率数据。

### 可以直接口述的 90 秒版本

> 我做的是一个面向多轮租房决策的 Agent。用户往往同时有预算、区域、采光和合同风险等要求，单次问答容易漏目标、丢约束，所以我把项目拆成模型决策和 Runtime 控制两部分。Runtime 用统一消息协议、事件和 Reducer 管理执行，所有工具经过同一个注册、校验、超时和错误处理入口。简单请求直接执行，复杂请求按需生成意图和参考计划；跨会话信息由 Redis 和 Chroma 承载的四层 Memory 管理，通用租房规则由独立 RAG 检索。找不到房时，Adaptive Workflow 只提供合法调整选项，预算等硬约束不能静默修改。后期我把工程测试和回答质量拆开，做了 Planning、Memory、RAG 等对比实验，并对 30 个真实 DeepSeek 场景回答做语义评估，辅助通过 26 个，平均 3.75/4 分，同时保留失败案例和实验局限。

## 2. 技术栈是什么、大致怎么用、为什么选

| 技术 | 它是什么 | 项目中怎么用 | 为什么适合这里 | 不能夸大的部分 |
| --- | --- | --- | --- | --- |
| Python ≥3.11 | 通用语言，提供类型提示、dataclass、asyncio | Runtime、领域服务、检索和评测 | Embedding、检索和模型应用生态集中，协议与状态模型容易表达 | Python 类型提示不是完整运行时校验 |
| dataclass / Protocol | 数据建模和接口约定 | RunState、TaskState、工具结果、Store 和 Provider 接口 | 让数据与行为边界直接可读，方便替换 Fake/Redis/真实 Provider | frozen 是浅层冻结，嵌套 dict 仍可变 |
| asyncio | 协作式异步并发 | HTTP 请求、模型等待、工具超时、锁续租 | 网络等待占主导，适合让多个独立 Run 共享进程 | async 不会让同步 Redis、阻塞 CPU 工作自动非阻塞 |
| DeepSeek API | 远程语言模型服务 | 主模型工具选择、最终回答、可选理解、上下文摘要、离线 Judge | 已有可用 API，通过 Adapter 复用现有消息协议 | 未做全面供应商横评，不能声称同价位最优 |
| Anthropic-compatible messages | 一种消息与 tool-use 协议形式 | 内部消息序列化为当前 DeepSeek 兼容接口 | 保留 assistant tool call 与 tool result 对应关系，隔离厂商差异 | 不是使用 Claude 模型，也不是训练了模型 |
| Redis | 内存键值存储，可配置持久化 | Working/Summary Memory、事件、快照、活动 Run、锁、幂等和任务状态 | 按 ID 读写、TTL、原子占位适合这些需求；可复用已有实例 | 数据可靠性依赖 Redis 持久化和备份配置 |
| Chroma | 向量检索数据库 | 用户画像存储、情景记忆向量召回、独立知识库 | 规模小、已有容器、接入简单，足以支持项目实验 | 没有证明比所有向量数据库更好 |
| BGE + Sentence Transformers | 文本向量模型及加载库 | 将中文文档和查询变为 768 维向量 | 中文场景、本地模型可用、避免每次请求外部 Embedding API | hash-v1 是测试向量，不能冒充 BGE 语义结果 |
| FastAPI + Uvicorn | HTTP 框架与 ASGI 服务 | 请求校验、生命周期、API 和健康检查 | 用少量适配代码把 Runtime 暴露成服务 | 并发上限是进程内限制，没有完整登录认证 |
| Vue 3 + Vite | 前端框架与构建工具 | 对话、健康状态、Run 续接演示 | 轻量展示后端闭环，不复制旧系统的大量页面 | 没有完整管理台、流式事件 UI |
| Docker Compose | 容器运行配置与服务编排 | 复用依赖镜像、Redis/Chroma 外部网络和模型挂载 | 解决宿主 Python 环境差异和容器地址问题 | 依赖本地镜像和外部网络，尚非全新机器一键部署 |
| MCP Streamable HTTP | 外部能力通信协议 | 高德工具发现、Schema 映射、远程调用 | 外部工具能进入统一执行管线，不用在业务层写死地图调用 | 当前是握手型 Tools 子集，没有完整 Resources/Prompts/Tasks |
| Prometheus 文本格式 | 指标暴露格式 | `/metrics` 输出事件投影后的统计 | 易于抓取，避免另建状态系统 | 暴露端点不等于已部署生产监控和告警平台 |
| pytest + 场景 Runner | 工程测试与任务回放 | 协议、状态、故障、业务规则和场景回归 | 把不变量和真实故障变为可重复检查 | 单测通过数不能代表用户任务完成率 |
| LLM-as-Judge | 用模型按 Rubric 评审回答 | 对已保存的真实回答作七维语义评分 | 补足关键词断言对同义表达的误判 | 未经人工校准，作为辅助信号 |

没有使用 LangChain/LangGraph 来承载主循环。这里的选型原因是：当前核心流程有界、顺序执行，用一个显式循环已经能够表达模型、工具、状态和预算关系。Python 手写让协议和控制权更容易检查；代价是消息转换、错误处理和测试需要自己维护。若未来需要大量图分支、人工节点和跨服务调度，应重新评估框架，不能声称手写永远更优。

项目借鉴 pi 和 s15 的清晰控制流思路，但没有逐文件移植它们。更准确的介绍是“参考其设计，用 Python 实现适合租房服务的 Runtime”，不能说“完全复刻 pi 内核”。

## 3. 一次真实请求怎么走完

用“先查上海预算 3500 的整租，再按采光推荐，并说明需要核实什么”举例。此处是机制示例，具体工具轨迹由模型响应、请求解析和预算共同决定。

```text
Vue / HTTP 客户端
  -> FastAPI 校验请求、处理 request_id 与 run_id/task_id
  -> Runtime 创建或恢复 Run
  -> MemoryReader 按范围读取记忆
  -> 复杂度门：是否需要额外理解
  -> 可选 IntentSet -> PlanCompiler -> PlanValidator
  -> 创建/载入租房 Task
  -> Context Providers -> 预算与必要压缩 -> ContextSnapshot
  -> DeepSeek Adapter
  -> 模型提出动作
       -> call_capability -> Registry/Schema/Policy/预算 -> ToolExecutor
                            -> ToolResult 进入 messages 和 EventLog
                            -> Task 观察结果 -> 再组装上下文
       -> update_task -> 校验合法调整 -> 更新任务
       -> ask_user -> WAITING_USER -> 用户补充后 resume
       -> final_answer / stop -> 收尾
  -> MemoryWriter 按条件更新四层记忆
  -> HTTP 返回 RunResult
  -> Trace、指标、评测读取事件和结果
```

必须能解释四个标识：

| 标识 | 表示什么 | 为什么不能混用 |
| --- | --- | --- |
| `user_id` | 用户范围 | 跨会话记忆和资源归属依赖它；当前未认证 |
| `session_id` | 会话范围 | 可共享会话记忆，但不会自动恢复某个 Run |
| `run_id` | 一次执行 | 恢复等待用户的原 Run，保留原消息和事件 |
| `task_id` | 跨 Run 的租房目标 | 原 Run 结束后仍可继续讨论同一个租房任务 |
| `request_id` | 客户端一次提交的重试身份 | 解决重复提交，不表示业务任务身份 |

## 4. 最值得主动讲的亮点顺序

1. **统一 Runtime 和状态所有权**：解释为什么工具、Planner、Workflow 不能各自控制执行。
2. **按需 Planning**：讲质量和调用成本的取舍，再给真实对比证据。
3. **RunContextCompactor 与四层 Memory 的边界**：能回答上下文和长期记忆的区别。
4. **受约束 Adaptive Workflow**：自主调整与用户硬约束如何同时成立。
5. **结构化工具、RAG 与证据边界**：防止“工具返回成功”等同于“事实可靠”。
6. **评测与失败归因**：从工程测试到真实模型语义质量，能讲具体失败样本。

持久化、幂等、MCP、Docker 和监控适合在追问时展开。不要开场把所有中间件名字念一遍。

## 5. 亮点：统一 Runtime，模型提出动作，系统掌握控制权

### 背景和真正需求

模型可以生成工具调用，但它不会天然遵守预算、不会可靠维护任务状态，也不能保证每个错误都有闭环。需要一个唯一入口来决定“这个动作现在能否执行、结果怎么记录、什么时候停止”。

### 选型与流程

`Runtime` 运行一个有界循环，模型响应解析为 `AgentAction`。主要动作包括最终回答、调用能力、询问用户、修改计划、调整任务和停止。不同动作都由 Runtime 接受，再转成事件和状态变化。

工具和 Workflow 返回数据；Context Provider 提供只读上下文；理解器输出假设；Planner 输出计划。它们没有独立执行控制权。

当前默认 `RunLimits` 包括：最多 8 轮、8 次工具调用、3 次失败工具调用、每工具 1 次重试、Run 30 秒、默认工具超时 2 秒。具体运行可注入不同限制；工具自身也有配置，不能把这些默认值说成所有实验都使用的固定值。

### 特殊情况和兜底

- 模型提出未知工具：拒绝并生成结构化结果。
- 超预算：Runtime 终止，不依赖模型自觉停止。
- 模型协议异常：走错误路径；特定有顺序契约的情况允许一次有界恢复。
- 用户缺信息：模型提出 `ask_user` 后进入 `WAITING_USER`。
- 模型给出计划修改：验证后接受，不允许直接修改状态。

### 成果、追问与边界

成果是模型、工具、计划、任务都共享一条执行和审计链路。

**问：这是 ReAct 吗？** 可以说使用了观察工具结果后继续决策的工具调用循环，但没有必要把它包装成完整 ReAct 论文实现，也不依赖可见思维链。

**问：Agent 的自主性在哪里？** 在已注册能力和预算内选择工具、决定继续/澄清/结束、选择合法任务调整。Runtime 决定动作合法性，模型决定下一步候选行为。

**问：当前是否所有复杂请求都能正确执行？** 不能。规则理解、工具参数和最终回答仍会出错。统一循环提供控制边界，不保证模型理解正确。

**方法论：**先确定执行控制权，再确定可接受动作、状态转移和预算。增加能力时接入已有入口，避免新增另一套循环。

代码：`runtime/loop.py`、`runtime/actions.py`、`runtime/state.py`；测试：`tests/runtime/test_happy_path.py`、`test_budgets.py`、`test_tool_errors.py`。

## 6. 亮点：EventLog、Reducer、Snapshot 各管什么

### 背景和选型

如果 Runtime、API、工具各自修改状态，同一事实可能出现多个版本，例如“工具成功了，但调用计数没增加”或“界面已结束，但 Run 仍在运行”。因此把运行事实收敛为事件，由 Reducer 推导 RunState。

```text
Runtime 接受结果 -> 追加 Event -> Reducer(previous, event) -> next RunState
                                       -> 保存 Snapshot
```

- EventLog 保存发生过的事实，是 Run 的规范事件来源。
- RunState 是当前执行视图，保存消息、状态、计数和引用。
- SessionSnapshot/快照用于加速恢复，可以结合后续事件重建。
- Memory 保存可选择读取的用户信息，不能替代事件历史。
- TaskStore 保存跨 Run 的任务状态，当前 TaskState 由 Runtime 更新。

### 特殊情况和边界

- 快照落后：读取快照之后的事件尾部补齐。
- 并发写同一 Run：事件序号检查用于发现冲突。
- 活动 Run 索引丢失：启动恢复可根据等待状态重建索引。
- 事件/快照/TaskStore 不构成跨存储事务；不能称为全系统原子 Event Sourcing。
- Redis 有保留周期，当前默认事件保留 7 天，不能声称永久审计。
- `frozen=True` 防止直接给 dataclass 字段重新赋值，内部 dict 仍可能被修改。正确性还依赖组件边界、复制和测试。

**问：为什么不用普通数据库 update？** 本项目需要重放状态和解释工具轨迹，追加事件更容易保留过程。简单 CRUD 没有这些需求时无需引入事件模型。

**问：事件溯源可以让外部世界回滚吗？** 不能。重放状态不会撤销已经发送的请求或付款，需要补偿或业务幂等设计。

**方法论：**给每类事实指定所有者；其他展示和统计尽量从事实源投影，减少双写。

代码：`runtime/events.py`、`runtime/reducer.py`、`runtime/persistence/`；测试：`test_reducer_replay.py`、`test_resume_persistence.py`。

## 7. 亮点：Canonical Messages 与 LLM Adapter

### 背景和选型

厂商的工具调用字段不同。如果领域层直接拼厂商 JSON，更换模型时 Runtime、工具和评测都会受影响。因此内部使用统一 Message/ToolCall/ModelResponse，Adapter 处理序列化和反序列化。

```text
ContextSnapshot -> Adapter -> DeepSeek 兼容接口
                           -> ModelResponse / AgentAction
```

执行工具后，必须保存 assistant 中的 tool call，并使用相同 `tool_call_id` 回写 tool result。错误和拒绝也需要对应结果，模型下一轮才能知道调用没有成功。

### 兜底与特殊情况

- 网络或 HTTP 错误：转为稳定模型错误，由 Runtime 收尾。
- 非法工具参数 JSON：不能当成正常业务参数执行。
- 截断响应：Adapter 有针对特定输出不足情况的有界重试；不等于所有失败都自动重试。
- 同步 HTTP 请求通过 `asyncio.to_thread` 移出事件循环，但取消协程不保证底层线程立即停止。
- 供应商配置可替换；目前没有真实验证所有 OpenAI/Anthropic 兼容服务。

**问：为什么摘要也用相同 Adapter？** 复用鉴权、模型协议、usage 和错误语义，减少重复供应商集成。摘要只做一次受限调用，不获得工具。

**问：Fake 的作用是什么？** 固定模型响应，让状态、预算、工具错误和多轮恢复可重复测试；不能证明真实模型质量。

**方法论：**把供应商变化隔离在协议适配层，内部只维护一种消息事实。

代码：`runtime/messages.py`、`llm/protocol.py`、`llm/serialization.py`、`llm/providers/deepseek.py`；测试：`tests/llm/`、`test_message_protocol.py`。

## 8. 亮点：按需理解与 Planning，减少额外模型调用

### 背景和真正需求

“预算 3000 找一套房”通常可以直接选工具；“先找房，再比较，并审查合同”需要防止遗漏子目标。让所有请求都经过独立规划会增加成本和延迟；完全不规划又可能漏步骤。

### 当前流程

1. `HeuristicComplexityClassifier` 用连接词、步骤词、歧义词和编号列表判断复杂度。
2. 简单请求跳过独立理解。
3. 复杂请求由理解服务输出 IntentSet，默认领域实现以规则拆句、分类和提取字段，也支持可选单次 LLM 理解。
4. IntentSet 包含意图、实体、依赖/独立等关系、缺失输入和歧义。
5. `DeterministicPlanCompiler` 对多目标/关系生成参考步骤，映射候选能力。
6. `PlanValidator` 检查依赖存在、无环、能力已注册，以及最多一个运行步骤。
7. Runtime 接受计划并投影到上下文，后续根据执行事件维护步骤状态。

### 真正的收益证据

真实 Planning 三臂实验各运行 27 次：当前复杂度门平均质量 0.9204，始终理解 0.9018，直接执行 0.9043。始终理解比当前门控多 25,697 输入 Token；直接执行节省输入 Token，但出现质量退化及一次参数修复耗尽。该分数来自冻结规则质量指标，不能改名为人工满意度。

### 特殊情况和边界

- 隐含多目标缺少连接词：规则门可能漏检。
- “再”等词会导致错误切分，分类也受规则顺序影响。
- IntentSet 的 `conflicts_with` 类型存在，不代表已实现通用冲突理解。
- `missing_information` 是解析产物，不保证自动进入等待；需要模型/Runtime 的问询动作。
- 计划图无环不代表目标完整，也不代表工具调用成功；语义覆盖仍需评测。
- 当前没有独立意图的真正并行执行，也没有意图缓存。

**问：意图识别与工具选择重复吗？** 理解器帮助拆目标和关系，主模型结合当前观察选具体动作。简单请求无需预先分类成固定菜单。

**问：为什么不是 LLM 直接生成所有计划？** 当前确定性编译器更便于限制能力引用和图结构，语义灵活性较低；不是所有规划都必须额外调用模型。

**方法论：**先定义“什么时候规划”的假设，用同输入对比门控、全规划和无规划，再看质量与总调用成本。

代码：`understanding/complexity.py`、`domain_understanding.py`、`service.py`、`planning/compiler.py`、`validator.py`；证据：`data/eval/strategy/p1_planning_deepseek.json`。

## 9. 亮点：Context Provider 与 RunContextCompactor

### 背景和选型

长任务会积累消息、工具输出和记忆。把 RunState 全部塞进模型既昂贵，也可能超过上下文窗口；直接只保留最近消息又可能丢掉早期预算和排除条件。

当前拆成两步：Provider 决定有哪些上下文块；Compactor 为下一次模型调用生成有界投影。

### 具体流程

1. Transcript、Capability、Understanding、Planning、Task、Memory Provider 收集各自内容。
2. Assembler 按优先级和预算选择块，记录被省略的 Provider。
3. Runtime 根据估算长度、消息量和压缩次数决定是否压缩。
4. 旧消息摘要 + 最近完整消息组成投影；必要时紧凑投影超长工具结果。
5. LLM Summary Client 接收旧摘要和消息，输出 summary、约束、决策、观察、未解决问题等结构。
6. 摘要调用不带工具，受时间和长度约束。
7. 原始 canonical messages 留在 RunState/EventLog，投影不覆盖事实源。

默认 HTTP 配置包含 32,768 上下文预算、4,096 输出预留和安全余量，soft/hard 阈值分别为 0.75/0.90；配置是应用的预算估计，不是对当前模型真实最大窗口的声明。

### 特殊情况和兜底

- LLM 摘要失败/为空/解析异常：确定性摘要回退。
- 单条用户消息或工具消息很长：处理该单条内容，避免只保留“最近消息”导致超长内容原样回传。
- tool call 与 result 处于裁剪边界：保留协议配对，不能留下孤立结果。
- 工具 Schema 很大：摘要对话无法减少 Schema 固定开销，不能反复空摘要期待解决。
- 达到压缩次数上限：后续由预算投影和终止边界控制，不无限调用摘要模型。
- Token 主要是估算，不能声称逐 token 精确计数。
- Provider 目前会整体省略某些超预算块，尚不是全面语义最优裁剪。

**问：压缩会不会忘记预算？** 会有风险。Task 有独立约束字段，摘要也要求保留约束，但并非所有普通请求都已有完整结构化事实存储。还需要长对话约束保留测试。

**问：LLM 摘要为什么不算另一个 Agent？** 它只有一次无工具转换调用，没有自主执行循环或状态写权限。

真实 Context 实验三策略各重复 3 次均通过，但只有一个长输入，不能宣称摘要一定优于简单截断。

**方法论：**先压结构化大输出，再压旧对话；保留原始事实、工具协议和当前任务状态，用独立保留案例验证信息损失。

代码：`context/assembler.py`、`compactor.py`、`summarizer.py`、`compaction_models.py`；测试：`tests/context/`、`test_context_compaction_integration.py`。

## 10. 亮点：四层 Memory，读写、范围和生命周期闭环

### 背景和选型

“当前刚说过什么”“本会话的摘要”“长期喜欢什么”“上次为什么排除某房”是不同问题，不能都用一个向量 Top-k 解决。

| 层 | 保存内容 | 当前后端 | 为什么这样用 |
| --- | --- | --- | --- |
| Working | 最近会话消息 | Redis | 按 user/session 读，有限条数和生命周期 |
| Summary | 当前会话压缩信息 | Redis | 按会话读取概览 |
| Profile | 稳定偏好 | Chroma | 当前按用户稳定 ID 精确取，并非全靠语义搜索 |
| Episodic | 历史事件和决策 | Chroma + Embedding | 带用户/会话范围的语义回忆 |

### 读取流程

`MemoryQuery -> QueryPolicy -> MemoryQueryPlan -> Reader -> 各 Store -> MemoryReadResult -> Context Provider`。

普通请求读 Working/Summary，非匿名用户可读 Profile。是否查 Episodic 由明确的当前会话/跨会话线索决定，普通请求不会因为一个模糊历史词就无界查询所有用户历史。当前决策原因优先使用本案件决策事实，避免历史相似文本替代当前事实。

Store 强制使用可信查询对象里的用户范围，不能让模型通过过滤参数指定另一个用户。

### 写入流程

`Run 收尾 -> MemoryWriter -> Working -> 按阈值 Summary -> Candidate Extractor -> Consolidator -> Profile/Episodic`。

长期写入要求 Run 完成、允许提取、且非 anonymous。候选以用户消息为来源，做敏感内容过滤、置信度检查、精确去重和版本更新。

当前规则实现并不要求所有偏好都有“长期/以后”字样：avoid 模式要求显式持久标记，而 prefer 模式中的该标记是可选的。不能照旧说明说“所有画像写入都必须有长期关键词”，更不能宣称零误记。

会话 Summary 默认仍由 `DeterministicSummaryCompactor` 生成；当前 Run 的 LLM 上下文摘要是另一条链路。

### 特殊情况和兜底

- Redis/Chroma 读取失败：分层返回 unavailable/partial，避免编造记忆。
- 写入失败：记录失败层，不覆盖已完成的业务回答。
- 用户更正偏好：支持精确目标的删除/更新；尚不是任意自然语言矛盾消解。
- 重复候选：候选指纹和稳定事件 ID 降低重复写入。
- 用户删除：LifecycleService 按 user/session 精确范围处理，失败按层报告。
- 删除 Memory 不会自动删除历史 EventLog 中的原始消息；当前不能承诺完整隐私擦除。
- TTL 只解决过期，不能代替所有业务上的陈旧事实判断。

### 成果和追问

真实 DeepSeek + Redis/Chroma 实验中，session-only 跨会话生命周期召回 0/3，完整 Memory 3/3，隔离检查两组均 3/3。样本很小，完整 Memory 还增加 Token 和约 5.6 秒平均延迟。

**问：四层是不是过度设计？** 四层是用途和生命周期分类，不是四个 Agent。当前复用两个后端和统一读写入口；如果需求只有单轮聊天，可关闭长期记忆。

**问：为什么不让 LLM 自己决定记什么？** 当前先采用可审计规则控制误写，代价是表达覆盖不足。未来可以让 LLM 产生候选，仍经校验/确认再写，不能直接覆盖画像。

**问：画像和情景记忆为什么不都存在 Redis？** Redis 也能实现；当前情景需要语义检索且已有 Chroma，选用它降低接入成本，并非 Redis 技术上做不到。

**方法论：**先区分事实类型和作用域，再设计读写时机、纠正、失效、删除与验证；“能召回”只是中间结果。

代码：`memory/policy.py`、`reader.py`、`writer.py`、`extraction.py`、`consolidation.py`、`lifecycle.py`；证据：`p3_memory_deepseek.json`。

## 11. 亮点：Embedding 抽象与向量空间版本

### 背景、选型和流程

情景记忆和知识库都需要“不同表达但含义接近”的检索。EmbeddingProvider 只负责文本到固定维向量；Store 负责数据和过滤；Policy 决定能查谁和查哪一层。

本地 BGE 通过 Sentence Transformers 加载，Compose 挂载本地模型，配置 768 维；测试可换 hash provider；也有 OpenAI-compatible Embedding 接口适配。

```text
文档 -> embed_documents -> 向量 + 文本 + 元数据 -> Chroma
查询 -> embed_query -> 带 scope 的 query_embeddings -> Top-k/阈值 -> 证据
```

### 兜底与边界

- 检查维度及有限浮点值，拒绝 NaN/Inf。
- 维度或模型不兼容时创建新 collection，不能强制混入旧集合。
- 相同维度不代表相同语义空间；换模型也要评估版本隔离和重建。
- 模型目录不存在/依赖缺失：启动检查或集成检查明确失败。
- hash-v1 用于确定性链路检查，分数不代表预训练语义能力。
- 向量距离/score 不是事实正确概率，阈值需要标注查询验证。

**问：为什么用 BGE 而不用聊天模型直接检索？** 向量召回为候选选择提供廉价接口，聊天模型用于后续理解与回答；这是当前资源条件下的选择，没有做全面 Embedding 排名实验。

**方法论：**版本化的不只是向量维度，还包括模型、归一化与检索分数含义。

代码：`memory/embeddings.py`、`memory/backends/chroma_stores.py`、`knowledge/backends/chroma.py`；测试：`test_embeddings.py`、`tests/integration/test_memory_semantic_live.py`。

## 12. 亮点：按需 RAG、来源保留与证据不足处理

### 背景和真正需求

用户问“这套房多少钱”应查结构化房源；问“一般押金条款怎么看”才需要知识。将所有内容都交给 RAG 会混淆用户事实、房源事实和通用规则。

知识库使用独立 collection，与 Profile/Episodic 分开；Runtime 只读检索，离线脚本负责导入。

### 当前实际流程

1. 加载维护的 Markdown 文档。
2. 按空行段落聚合，超过 `max_chars` 的长段固定长度切分，默认上限 900 字符。
3. 生成带 doc/chunk ID、source、version、effective_date 等字段的 chunk。
4. 生成 Embedding 后 upsert。
5. 模型按需选择 `search_rental_knowledge`。
6. Registry/Executor 校验后执行向量查询，按 top-k、domain、阈值筛选。
7. 返回引用标识、内容和状态，作为 tool result 进入下一轮模型。

这里必须修正一个历史描述：当前 `chunking.py` 不是标题树语义切分，也没有已实现的 BM25 + Dense Hybrid、RRF 或 Cross-Encoder 重排。不要按这些技术写简历。

### 特殊情况和兜底

- 无匹配：返回 `no_match`，模型应说明缺少知识依据。
- 只有相似但不适用文本：需结合来源和适用范围，不能把相似度当法律适用性。
- Embedding/Chroma 不可用：结构化错误，不伪造引用。
- 未命中 RAG：可以继续利用已获得的合同原文或结构化业务事实，但需注明来源边界。
- 文档版本和有效日期可保留；这不等于所有路径已实现自动 stale 拦截。
- 演示文档不代表实时法规库，不提供法律结论。

### 成果和追问

真实 RAG 对比各 9 次：关闭 RAG 的任务质量 5/9，当前 RAG 9/9；RAG 证据支持 0/9 对 9/9。这个“证据支持”是实验预定义检查，不能直接改写成独立人工事实准确率。

**问：如何定位 RAG 错误？** 先看正确片段是否召回，再看片段是否进入上下文，最后看回答是否正确引用和限制结论。三段错误的修复方式不同。

**问：RAG 封装成 MCP 了吗？** 当前 RAG 是本地注册工具，项目是外部 MCP Client；没有把 RAG 导出成 MCP Server。可以作为扩展方案，不能说已经完成。

**方法论：**检索质量与最终回答质量分别测量；每次只改变分块、模型、阈值、重排或回答提示中的一个主要因素。

代码：`knowledge/chunking.py`、`ingestion.py`、`retriever.py`、`capabilities/knowledge.py`；证据：`p4_rag_deepseek.json`。

## 13. 亮点：Tool Registry 与统一执行边界

### 背景和选型

如果本地函数、Workflow 适配器和 MCP 工具各有自己的入口，就会重复校验、遗漏超时和审计。当前都转换为统一 ToolSpec，在调用前走同一条管线。

```text
resolve -> 可执行类型检查 -> input schema -> Policy
        -> timeout 执行 -> output 大小/schema -> ToolResult
        -> Runtime 事件与 message 回写
```

ToolSpec 包括名称、描述、版本、输入/输出 schema、来源、超时和输出大小限制。描述负责帮助模型正确选择，schema 和执行器负责硬性检查。

### 特殊情况和兜底

- 未注册：`not_found`。
- 注册但不可执行：`not_executable`。
- 参数不合格：`invalid_arguments`，附修复信息。
- Policy 拒绝：`unauthorized`。
- 超时：结构化 timeout，并标记可重试性。
- 输出过大：`output_too_large`，避免巨量结果直接塞模型。
- 输出 schema 不符合：`invalid_output`。
- MCP 输出：带不可信来源标记，不能提升成系统指令。

### 必须诚实说明的实现边界

- 当前默认 Policy 为 `AllowAllPolicy`，有可替换入口，但没有完整权限产品。
- `ToolPolicy.check()` 当前只接收 spec/call/run_id，不能声称其自身已经实施用户级 RBAC。
- Run/Task 归属和 Memory 用户过滤由各自资源边界实现；不等于请求身份可信。
- schema 校验是项目自实现子集，不是完整 JSON Schema 标准验证器，复杂 MCP Schema 需要额外兼容测试。
- 输出大小估算用了 `json.dumps(default=str)`，不能声称所有自定义对象都被严格拒绝为非 JSON。
- 线程里执行的同步工具超时后不保证底层任务被杀死；有副作用操作需要独立业务幂等。

**问：工具很多时模型怎么选？** 当前按注册目录暴露 schema，没有完善的语义工具路由；后续需要根据目标缩小候选，再验证遗漏率，而不是无限增加提示词。

**方法论：**把工具选择提示与执行正确性分开；权限和参数检查依赖程序，不能只写在 Prompt 中。

代码：`tools/spec.py`、`tools/executor.py`、`capabilities/registry.py`、`runtime/policy.py`；测试：`tests/tools/test_executor.py`。

## 14. 亮点：MCP 外部工具接入

### 背景和选型

地图是房源距离、路线等问题的潜在外部能力。使用 MCP 的价值是复用外部工具描述和调用协议，不需要把高德调用写死在租房 Workflow 中。

### 具体流程

`MCPManager -> initialize -> notifications/initialized -> tools/list -> MCPToolAdapter -> ToolSpec/Registry -> tools/call -> ToolResult -> 模型`。

远程工具默认添加 provider 前缀，减少本地命名冲突；映射 inputSchema/outputSchema，保留 provider、remote_name 和来源。Client 支持分页发现，有页数上限。

### 特殊情况和兜底

- 默认可选依赖：发现失败记 unavailable，本地能力仍可使用。
- 配成 required：初始化失败可阻止应用就绪。
- 网络超时、远端 `isError`、协议错误：转换统一工具错误。
- MCP 返回的文本是外部数据，不能覆盖 Runtime 指令。
- API Key 不进入模型 Schema；URL query 带 Key 的实现还需注意异常和 HTTP 日志脱敏审计，不能无证据宣称绝无泄露风险。

### 追问边界

**问：MCP 和 Function Calling 区别？** Function Calling 是模型提出结构化调用的一种形式；MCP 定义客户端与外部能力服务通信。这里 Adapter 把远端工具映射为模型可见工具，Runtime 继续负责执行控制。

**问：项目实现了 Server 吗？** 没有面向外部导出租房能力的 MCP Server，当前主要是 Client。

**问：高德现在一定可用吗？** 取决于开关、Key、网络与协议兼容性。离线 Transport 测试只证明客户端链路，不能冒充实时高德成功。

当前没有完整 Resources/Prompts/Tasks、OAuth、发现缓存，也未实现未来其他 wire family 的完整兼容。

**方法论：**协议接入只新增适配层，不能给外部能力开一条绕过注册、预算、错误和审计的后门。

代码：`mcp/client.py`、`transport.py`、`adapter.py`、`manager.py`；测试：`tests/mcp/test_client_and_adapter.py`。

## 15. 亮点：确定性租房推荐与可信证据

### 背景和选型

推荐涉及预算、租赁方式和户型等硬条件，也涉及采光等软偏好。让模型直接猜测排序和理由，容易推荐超预算房源，或用不存在的通勤信息解释排名。

### 具体流程

1. Repository 按请求过滤结构化候选。
2. 读取当前案件中已排除的 listing_id。
3. 计算可用维度分数。
4. 根据偏好设置权重并排序。
5. 返回候选、维度、理由、取舍、缺失字段、排名和 A/B/C 别名。
6. LLM 根据工具结果组织比较和解释。

当前真正参与评分的主要是预算匹配和朝向采光代理；flexibility、risk、commute 在评分器中仍为 `None`。不可用维度不进加权平均分母。

```text
总分 = Σ(可用维度分数 × 权重) / Σ(可用维度权重)
```

排序还利用可用维度数、租金和稳定 ID 作为后续依据。确定性打分不是训练得到的推荐模型。

### 数据和事实边界

- 默认演示数据为 `data/demo/listings.json`。
- 旧项目 24 条 fixture 保留为独立文件。
- 另有 270 条规范化历史快照，可通过路径配置选择；不能说所有运行默认都用 270 条。
- 修复重复 ID、保留来源及 normalization 信息；推断城市不能变成已实测位置。
- 缺少地铁、通勤、押金字段时保留未知，不补造。
- 南向只是采光代理，不等于无遮挡、实测日照好。

### 比较、风险和公开证据

房源比较、看房清单、合同审查和风险筛查均有领域模块。风险工具的“未命中显式信号”不等于房源安全。

公开证据分两步：搜索候选，再生成关联报告。精确 ID、URL、地址与“仅同名小区”区别处理。默认真实公开网页 Provider 不可用；报告不应宣称产权或真实性已经核验。

### 成果、追问与方法论

8 个预定义推荐案例中，两臂硬约束违反率均为 0；当前 Top-3 质量 1.0，租金基线 0.9583；排序一致性 1.0 对 0.9167；采光偏好满足率 0.8333 对 0.6667。

**问：为什么不用学习排序？** 当前没有真实点击、成交和偏好标签，规则能解释也能对照评测；有足够反馈后才有依据训练排序。

**问：未知字段怎么处理？** 不作为满足条件的已知证据，返回缺失信息并提示核验。不同过滤字段要看 Repository 的具体语义，不能笼统保证每种未知都会被严格排除。

**问：RAG 能证明某房安全？** 不能。通用知识不是目标房源的特定证据。

**方法论：**硬过滤、软排序和自然语言解释分别验证；所有理由回到结构化事实，未知维度显式缺失。

代码：`domain/rental/recommendation.py`、`in_memory.py`、`verification.py`、`risk.py`、`contract_review.py`、`decision.py`。

## 16. 亮点：Adaptive Workflow 与长期 Task

### 背景和真正需求

一次搜索没有结果时，合理行为可能是扩大区域、调整面积、询问是否加预算，再继续搜索。把固定步骤串完会失去灵活性；让模型随意改用户预算又不安全。

### 当前设计

- Run：一次执行，拥有消息、工具回合和预算。
- Task：跨 Run 用户目标，拥有约束、候选引用、观察、反馈、搜索轮次和调整次数。
- Workflow：观察一个结果，提出有限合法选项；不搜索、不调用 LLM、不运行循环。
- Runtime：接受模型选定的 Patch，校验、记录和保存。

无结果时可能提出扩大区域、放宽地铁偏好、降低最低面积或询问提高预算。模型也可询问、结束、继续比较，并非每个任务必须走遍固定工具。

### 特殊情况和边界

- 明确最大预算、城市、卧室数和租赁方式放入硬约束，不允许自动修改。
- 调整必须属于当前 Workflow 生成的合法选项，受次数和搜索轮数约束。
- 用户反馈后可通过 `task_id` 创建新 Run，延续同一个 Task。
- Task 不重复保存完整消息历史，只存任务相关状态。
- 当前示例把 district 当软偏好；尚未完整识别“只在某区”等自然语言硬性限定。面试时必须指出这一风险，不能说任意明确区域约束都已保护。
- 当前是前台有界任务，没有后台持续执行、独立调度器或多 Agent。

**问：工作流写死了还有自主性吗？** 规则限定可接受调整，模型在合法范围内决定下一步。受约束自主性适合有用户预算和业务风险的场景。

**问：任务一定自动完成吗？** 不一定，可能等待用户确认或在预算耗尽后终止。完成条件不能用“工具调用过”替代。

**方法论：**把“不可突破的边界”与“可以选择的路径”分开设计，允许模型探索，但不让它改写授权。

代码：`tasks/`、`workflows/`、`domain/rental/workflows/rental_search.py`；测试：`tests/tasks/`、`test_agentic_task_loop.py`。

## 17. 亮点：持久化恢复、幂等与故障降级

### 背景和技术选择

HTTP 会重试、用户会刷新页面、进程会重启。项目需要区分“请求重试”“等待用户后恢复”和“跨 Run 继续任务”。Redis 提供共享状态和原子占位，适合当前小规模服务。

### 三条链路

**恢复：**保存事件和快照；`run_id` 只恢复 WAITING_USER；启动时重建等待索引，对可获得锁的遗留 RUNNING Run 追加终止事件，不盲目重放未知副作用。

**幂等：**按 user/session/request_id 生成键，原子 SET NX 占 PENDING；重复首次请求返回冲突，完成后缓存结果；owner token/CAS 避免旧 Worker 覆盖新占位。

**租约：**获取短期 Run 锁，heartbeat 续租，Lua 按 owner token 释放/续租，避免删掉别人的锁。

### 特殊情况和兜底

- 请求执行中崩溃：PENDING 依靠 TTL 回收，不能承诺立即重试成功。
- Run 锁失效：当前记录告警并结束续租；没有 fencing 阻止旧 Worker 在锁丢失后所有外部动作。
- 工具已经产生副作用但网络断开：request_id 无法证明外部动作只发生一次。
- 多副本启动：恢复前尝试获取锁降低误关活跃 Run 的风险，但没有完整分布式协调证明。
- Redis 不可达：HTTP 默认 Redis 模式装配失败，不能默默切成内存并假装持久化成功。
- Run 超时取消：记录终止并进行受限 Memory 收尾；底层线程可能尚在完成网络工作。
- 推荐等步骤失败：保留已成功结果，解释缺失步骤。

### 成果和追问

故障对比各 9 次，有用结果保留率由直接停止的 0.5 到当前策略的 0.8333，同时增加了 Token 和延迟。这里只能说在指定故障实验中结果保留更好。

**问：实现 exactly-once 了吗？** 没有。请求去重、执行锁和外部副作用幂等是不同问题。

**问：为什么不用消息队列？** 当前前台有界执行不需要独立 Worker 队列；若要后台长任务、可靠投递或跨实例调度才重新评估。

**问：为什么不自动重试所有失败？** 非法参数、未知工具和稳定无匹配重复调用没有收益；副作用未知时盲重试更危险。

**方法论：**先分类失败是否可修复、可重试、可降级，再分配有限预算；优先保留已证实结果。

代码：`runtime/persistence/redis_store.py`、`runtime/loop.py`、`api/main.py`；测试：`test_resume_persistence.py`、`test_cancellation.py`、`tests/api/test_main.py`。

## 18. 亮点：事件驱动可观测性与可运行的服务边界

### 观测流程

`EventLog -> TraceProjector -> RunTrace/ToolSpan/ModelSpan -> MetricsAggregator -> JSON/Prometheus`。

记录 Run 状态、模型/工具耗时、错误、Token 和可用成本。Context 摘要模型调用也可以从事件投影成单独 ModelSpan，避免只统计主循环漏掉摘要开销。

接口有单 Run 状态/Trace、汇总观测、`/metrics`。Trace 不推进 Run，也不维护第二套业务状态。

### 技术取舍和边界

- 输入/输出 Token 来自 Provider usage；预算估算 Token 与真实 usage 要区分。
- 成本 = 输入 Token × 单价 + 输出 Token × 单价；当前价格未配置，状态为 `not_configured`。
- 目前不是完整账单核对，没有全面建模缓存命中计价和所有供应商收费细节。
- 基于保留窗口事件计算的指标受 TTL 和重启影响，不能冒充永久累计、永不下降的生产 Counter。
- 没有完整 OpenTelemetry 分布式追踪或成熟 Grafana 大盘。
- 指标维度应控制基数，不把用户消息、Key 或每个 run_id 都变成 Prometheus label。

### HTTP 和部署

FastAPI 只处理传输和资源边界：校验请求、幂等、进程内 Semaphore、错误映射和生命周期。默认进程内最多 4 个 Run；外层请求超时 35 秒与 Runtime 默认 30 秒有区别。

进入 Runtime 并正常得到 RunResult 后，即使 status 是 failed/terminated，HTTP 也可以返回 200；422、409、503、504 表达请求或服务边界问题。

Docker 使用依赖镜像、源码挂载、本地 BGE 挂载以及已有 Redis/Chroma 外部网络。`check_container.py` 检查 build id、HTTP、远程服务和 Memory，防止源码已改而服务进程仍跑旧代码。

### 追问

**问：健康检查为什么两个？** live 检查进程能响应，ready 检查服务依赖准备好。可选 MCP 失败不必让所有本地能力不可用。

**问：async 是否解决所有阻塞？** 没有，持久化仍使用同步 Redis，底层网络线程和 BGE 推理也要分别分析。

**问：身份检查安全吗？** 当前根据传入 user/session 做归属验证，没有认证中间件，调用者仍能伪造身份。不是生产安全承诺。

**问：别人 git clone 能直接部署吗？** 当前依赖本地可用镜像、外部网络和模型目录，不能保证。需要可构建镜像、配置模板、独立基础设施启动方案和新机器验收。

**方法论：**区分应用就绪、基础设施就绪、模型可调用和业务完成；将各层故障暴露为可检查状态。

代码：`observability/`、`api/main.py`、`api/lifecycle.py`、`api/version.py`、`docker-compose.yml`、`scripts/check_container.py`。

## 19. 亮点：从工程测试到真实模型任务质量

### 背景和真正需求

工具选对、状态结束，并不代表回答解决了用户问题。原先只查关键词又会把语义等价表达误判失败。需要分别验证执行纪律、结构化业务质量和自然语言有效性。

### 三种证据怎么配合

| 层 | 主要检查 | 主要证据 | 能说明什么 |
| --- | --- | --- | --- |
| 工程回归 | 协议、序号、预算、错误、工具约束 | pytest、Fake 场景 | 系统遵守工程不变量 |
| 确定性任务质量 | 子目标、硬约束、工具/证据和冻结回答要求 | Rubric + 实际轨迹 | 可审计的质量代理 |
| 语义质量 | 完整性、证据、安全、可执行性 | DeepSeek Judge + 审核材料 | 辅助判断回答是否有效 |

每个质量维度记录 score、applicable、evidence、failure_reason、scorer_type 和 rubric_version。不适用为 null，不作为满分混入平均。

### 真实实验流程

1. 审查 30 个已有场景和断言，补目标、子目标、参考事实、禁止结论。
2. 冻结 Rubric、实验矩阵和 10 个 holdout。
3. 定义 A/B/C、固定条件、重复次数和判断标准。
4. 真实 DeepSeek 跑当前策略及对照，保存答案、工具、事件、Token、延迟。
5. 按理解、规划、工具、检索、记忆、回答、基础设施分类失败。
6. 仅在归因明确后考虑单因素修改，再做原场景和 holdout 复验。

provenance 包括 Git 版本/dirty、catalog/rubric/config hash、provider/model、策略臂、场景、重复编号和 run_id。dirty 标记诚实说明状态，但单独 SHA + dirty 仍不足以精确重建未提交源码，应进一步保存 diff/构建产物。

### Judge 怎么做

读取已保存答案及场景目标、工具输出和 Rubric，再调用 DeepSeek 按七个维度打 0～4 分：目标理解、完整性、证据、约束、安全、可执行性和回答有效性。本地重算平均分；辅助通过要求总分至少 3，证据与安全维度均至少 3。

Judge 只评已保存回答，不会自动修复或重跑原 Agent。当前未完成人工校准，使用同模型家族还可能有偏差；规则分也作为输入参考，存在评分锚定风险。未来应盲化原分、抽样人工双评、检查分歧和评分稳定性。

### 这部分最有价值的发现

原确定性回答有效性为 56.7%，不能直接解释为真实语义完整性只有 56.7%。部分回答因没有命中固定词组而失败，Judge 才识别出其语义合格。另一方面，S28 工具轨迹在规则层被接受，Judge 却指出推荐失败未披露，说明规则也会漏掉真实问题。

**问：为什么不全部用 Judge？** 参数和事件不变量更适合代码检查；Judge 可能波动、偏置或误读证据。两者测量对象不同。

**问：保留集失败怎么解释？** P0 严格二值为 2/10，P7 为 0/10，均值约 0.6017 到 0.6233；P7 没改生产策略。它暴露输出波动/口径敏感性，但没有足够重复和人工标签，不能断定完全是评分器问题，也不能宣布泛化通过。

**问：实验后改了多少业务策略？** P1～P7 没有充分证据支持可归因的生产策略替换，因此主要增加实验能力并保留原策略。不能把所有对比收益写成“优化前后提升”。

**方法论：**先定义可证伪假设和质量口径，再运行模型；保留失败与负结果，区分架构错误、数据错误、模型错误和评分错误。

代码：`evaluation/runner.py`、`quality.py`、`quality_models.py`、`provenance.py`、`judge.py`；测试：`tests/evaluation/`。

## 20. 实际成果：哪些数字可以讲，分别说明什么

| 证据 | 数据 | 正确解释 | 不可改写为 |
| --- | --- | --- | --- |
| 历史工程场景实测 | DeepSeek 27/30，固定 8 场景各 3 次为 24/24 | 指定场景契约及重复面板 | 所有真实用户 90% 满意/成功 |
| P0 规则任务质量 | 16/30；回答有效性规则命中 56.7% | 冻结规则口径结果 | 人工语义质量、真实完整性 |
| 30 回答语义 Judge | 26/30；均分 3.7476/4 | 30 个保存回答的辅助语义评估 | 业务成功率 86.7%、人工正确率 |
| Planning | 三臂各 27 次；0.9204/0.9018/0.9043 | 冻结场景下当前门控的质量成本取舍 | 全场景最优、普遍降本比例 |
| Context | 三策略各 3 次均通过 | 单个长输入的初步实验 | 已证明 LLM 摘要普遍最佳 |
| Memory | 生命周期 0/3 vs 3/3，隔离均 3/3 | 小样本跨会话链路与行为收益 | 全用户记忆准确率 100% |
| RAG | 任务质量 5/9 vs 9/9 | 指定知识任务中有检索的对照收益 | 法律事实准确率 100% |
| Domain | 8 案例，Top-3 0.9583 vs 1.0 | 预先参考规则下的领域服务排序 | 用户点击率、成交率提升 |
| Failure | 结果保留率 0.5 vs 0.8333 | 指定故障条件下保留更多有用结果 | 整体成功率提升 33.3% |

这些报告不是同一次运行、同一评分器，不能拼成一条“从 53.3% 提升到 90% 再到 93.7%”的改善曲线。3.75/4 也不能简单换算成业务成功率 93.75%。

### 建议的项目成果表达

> 围绕找房推荐、候选比较、合同审查和历史决策追溯构建多轮租房 Agent；在 30 个真实 DeepSeek 场景回答上，基于目标、约束、工具事实和证据边界进行七维辅助语义评估，26 个达到通过线，平均 3.75/4 分。通过单因素对照实验验证按需规划、四层记忆和 RAG 的适用收益，并定位出链接漏回写、失败未披露、证据不足等具体回答缺陷。

若简历空间有限，可以只写“30 个真实场景、辅助语义均分 3.75/4”，面试时主动说明样本、Judge 和局限。

### 四个真实失败案例怎么讲

| 案例 | 保存答案中的问题 | 工程启示 | 下一步合理改法 |
| --- | --- | --- | --- |
| S07 | 工具已有 URL，回答没有返回链接 | 工具成功不等于交付完整 | 给链接类任务声明必交付字段，终答前检查 |
| S09 | 超时后最终内容不足，没完整保留已有结果和下一步 | 降级应围绕用户已获得价值 | 用已完成结果生成确定性降级骨架，再允许模型解释 |
| S14 | 未披露 no_match，普通规则说得过于确定 | 检索状态要影响回答允许范围 | 增加 no_match 状态与回答断言，限制无来源确定结论 |
| S28 | 推荐参数失败，回答没有告知 | 错误透明性属于任务质量 | 修复参数映射与有限重试，并明确未完成步骤 |

当前 Runtime 已有部分参数修复和降级代码，但这些 Judge 结果来自保存的基线答案。没有对同输入重跑前，不能说四个问题已被修复并证实改善。

## 21. 面试追问速查：如何把回答落在项目上

下面给出常见追问的回答锚点。不要只背关键词，要能结合对应章节画出流程。

| # | 面试官问题 | 回答锚点 |
| --- | --- | --- |
| 1 | 为什么做租房 Agent？ | 多轮决策、多个目标、硬约束、证据与历史原因 |
| 2 | 和聊天机器人区别？ | 模型通过工具观察环境，并在 Runtime 中循环推进任务 |
| 3 | 真正用户是谁？ | 面向租房决策的演示定位；暂无上线用户数据 |
| 4 | 为什么不用大 Prompt 全解决？ | 事实计算、外部访问、状态和预算需要代码控制 |
| 5 | 你自己做了什么？ | 按实际负责内容讲 Runtime、工具、记忆、评测；参考项目不冒充原创算法 |
| 6 | 为什么 Python？ | 检索/Embedding 生态与当前资源；非语言优越论 |
| 7 | 为什么不 LangGraph？ | 当前有界顺序循环易读，未来图需求复杂再评估 |
| 8 | pi/s15 借鉴什么？ | 控制流、能力边界、上下文思想；没有逐文件迁移 |
| 9 | 为什么 DeepSeek？ | 现有 API 与兼容接入；没有全面模型选型实验 |
| 10 | 如何换供应商？ | LLMClient 和 canonical message 隔离；需适配与协议测试 |
| 11 | 什么是一次 Run？ | 一次执行，终点可能完成、等待、失败或终止 |
| 12 | 为什么 Session 不等于 Run？ | 会话可有多次执行，恢复要明确 run_id |
| 13 | Task 和 Run 有何区别？ | 用户长期目标对比一次执行 |
| 14 | 谁能改状态？ | Runtime 接受结果，通过 Event/Reducer 改 RunState |
| 15 | Reducer 有什么用？ | 状态推进可测试、可重放，不做外部 I/O |
| 16 | frozen 就完全不可变？ | 浅冻结；嵌套 dict 仍需边界与复制 |
| 17 | 快照和事件谁可信？ | 事件是规范运行事实，快照是恢复加速投影 |
| 18 | 日志和 EventLog 区别？ | 调试文本对比结构化运行事实/状态推进 |
| 19 | 崩溃后能继续所有动作？ | WAITING_USER 可恢复；未知 RUNNING 副作用不盲重放 |
| 20 | 工具结果如何回模型？ | 配对 tool_call_id 的 message 和事件，再下一轮 |
| 21 | 失败也要回写？ | 要，否则模型不知失败且协议不完整 |
| 22 | Schema 能防止所有错误？ | 只处理声明的结构，业务语义和权限另检查 |
| 23 | 参数错了怎么做？ | 结构化错误 + 有限修复，不无限重试 |
| 24 | 工具输出太大？ | 执行输出上限 + 上下文紧凑投影 |
| 25 | 线程超时会停止工具吗？ | 不保证，需要外部取消/幂等机制 |
| 26 | Policy 是否真有权限？ | 默认 AllowAll；已有接口和资源归属检查，无完整认证 |
| 27 | Prompt 注入怎么防？ | 外部结果不可信、不能改系统控制；测试不是绝对安全证明 |
| 28 | 每次都意图识别吗？ | 简单请求跳过，复杂度门触发理解 |
| 29 | 多意图怎么表示？ | IntentSet + 关系 + 缺失输入/歧义 |
| 30 | 规则理解有什么弱点？ | 隐含多目标、复杂中文切分、实体提取错误 |
| 31 | Planning 和 Workflow 区别？ | 参考步骤图对比领域观察与合法调整策略 |
| 32 | Plan 无环就正确？ | 只保证结构，语义覆盖和实际完成需评测 |
| 33 | 为什么不全规划？ | 对比质量、Token、延迟，当前门控更合适 |
| 34 | 多意图并行实现了吗？ | 没有通用并行计划执行 |
| 35 | 缺信息自动等待吗？ | 字段本身不够，需要 ask_user 动作与状态转移 |
| 36 | 上下文为何拆 Provider？ | 来源、优先级和预算可单独检查 |
| 37 | Context 和 Memory 区别？ | 当前模型输入投影对比可持久保存的信息 |
| 38 | 摘要何时触发？ | 长度/消息阈值、预算、次数限制，非每轮调用 |
| 39 | 摘要失败怎么办？ | 确定性回退，保留原始事实 |
| 40 | 为什么不一直扩大窗口？ | 成本、相关性和模型使用能力不随长度线性改善 |
| 41 | Token 估算精确吗？ | 输入预算估算与 Provider usage 分开 |
| 42 | 四层记忆必要吗？ | 四种读写/生命周期需求，而非四套 Agent |
| 43 | 画像如何纠正？ | 显式候选、精确删除/合并、版本，不是无限语义推理 |
| 44 | 如何避免串用户？ | Store scope 和精确查询；身份真实性仍依赖未来认证 |
| 45 | Memory 删除彻底吗？ | 四层服务内精确删除，EventLog 原文另有生命周期 |
| 46 | 为什么需要 Embedding？ | 语义相似召回，不能替代事实判断 |
| 47 | 换向量模型怎么办？ | 版本化 collection、重建和验证，不只看维度 |
| 48 | BGE 和 DeepSeek 分工？ | 文本向量对比理解/生成 |
| 49 | RAG 如何分块？ | 段落聚合 + 长段字符切分，非标题树/混合检索 |
| 50 | 检索不到怎么办？ | no_match + 不确定性 + 保留其他事实 |
| 51 | 检索到了为何还错？ | 证据投影、适用范围、引用和推断边界逐段查 |
| 52 | RAG 与 Memory 共享库安全吗？ | 服务可共享、collection/用途/过滤隔离；无完整租户安全证明 |
| 53 | RAG 封成 MCP Server 了吗？ | 尚未；当前是本地知识 Tool + 外部 MCP Client |
| 54 | MCP 与工具调用区别？ | 外部协议与模型调用表达是两层 |
| 55 | MCP 服务挂了怎么办？ | 可选服务降级，required 服务影响就绪 |
| 56 | 推荐为什么确定性？ | 数据小、缺反馈标签、规则易验证解释 |
| 57 | 不知道的评分项怎么办？ | null，不进分母，保留 missing_fields |
| 58 | 风险低就安全吗？ | 只代表规则覆盖信号，不等于真实性核验 |
| 59 | 房源是真实实时的吗？ | 历史快照/演示数据，不保证当前在租 |
| 60 | Workflow 是否写死自主性？ | 合法选项受限，模型选择路径；不自动改硬预算 |
| 61 | 请求重试是否重复执行？ | 原子 claim、结果缓存；无 exactly-once 保证 |
| 62 | 锁 TTL 不够怎么办？ | heartbeat 续租；锁丢失仍有 fencing 缺口 |
| 63 | Redis 能保证不丢数据？ | 看 AOF/RDB、备份和故障策略，客户端写成功不够 |
| 64 | 为什么有 API 200 + failed？ | HTTP 接受和业务 Run 结果分层 |
| 65 | 容器起来了为何代码没生效？ | 进程未重启，build id 和容器验收检查 |
| 66 | 成本怎么算？ | usage × 配置单价；当前未配价，不报零元 |
| 67 | 30/30 能证明什么？ | 指定确定性场景契约，不能等于用户满意 |
| 68 | Judge 准吗？ | 辅助，需人工校准、盲化和重复检查 |
| 69 | 56.7% 和 26/30 矛盾吗？ | 评分对象/方法不同，逐场景分歧分析 |
| 70 | 如何证明某策略有价值？ | 同输入单因素 A/B、重复、holdout、质量成本联合看 |
| 71 | 哪个策略已普遍最优？ | 当前证据没有支持普遍最优 |
| 72 | 下一步最值得改什么？ | 校准评测、复验四个终答缺陷、扩大 Context/保留样本 |

## 22. 同类问题的一套解决方法

### 方法一：先描述用户交付，再划分组件

1. 写出用户输入、可用事实和期望交付。例如不是“调用推荐工具”，而是“返回符合预算的候选及理由、未知项和下一步”。
2. 列出不能被擅自修改的约束。
3. 确定每类事实的唯一维护者。
4. 定义模型可以提出什么动作。
5. 用事件、状态和验收条件连接组件。

适用：客服、旅行、采购等多步骤 Agent，避免每个组件有功能却无法闭环。

### 方法二：沿链路定位，不看到坏答案就改 Prompt

```text
用户目标是否完整识别？
  -> 约束是否存入状态并进入本轮输入？
  -> 工具是否选对、参数是否符合？
  -> 业务数据/检索证据是否足够？
  -> 工具结果是否正确回写？
  -> 最终回答是否使用、披露并完整交付？
  -> 评分规则是否正确反映语义？
```

S07 应优先查交付字段，S14 查 no_match 的证据策略，S28 查参数和失败透明性。三者不能都靠“你要认真回答”解决。

### 方法三：每次只改变一个主要因素

先冻结输入、模型配置、工具集合、预算和评分，再改变规划开关、上下文策略或记忆开关。记录调用数、Token、延迟和质量，用配对场景、重复运行和 holdout 检查。

如果多个 Prompt、Embedding、chunk、top-k 同时改了，结果变好也难以知道原因。模型服务版本和顺序效应也可能影响实验，应尽量记录，后续可交错运行策略臂。

### 方法四：按失败类型设计兜底

| 失败类型 | 合理动作 | 应避免 |
| --- | --- | --- |
| 参数结构错误 | 有限修复并重新校验 | 无上限重试 |
| 缺用户关键约束 | 明确询问，必要时等待 | 猜预算、区域 |
| 无匹配房源 | 提出合法放宽选项或询问 | 静默提高预算 |
| 无知识证据 | 说明范围和不确定性 | 编造引用 |
| 下游超时 | 保留已成功部分并披露失败 | 宣称完整成功 |
| Memory 不可用 | 标记限制，使用当前事实 | 伪造历史 |
| 副作用状态未知 | 停止自动重放，人工确认/业务查单 | 因 HTTP 失败立即重做 |
| 指标口径不可信 | 检查样本与评分器，保留旧结果 | 改断言制造提升 |

### 方法五：质量、成本和边界一起讲

好策略不等于调用最多，成本低也不等于完成好。至少同时看任务质量、硬约束、错误透明性、Token、延迟和额外服务依赖。样本少时给案例与局限，不给虚假的普遍性结论。

## 23. 面试准备清单与证据入口

### 至少亲手看懂的六段代码

1. Runtime 一次模型调用后如何处理工具和结果。
2. Reducer 如何根据事件更新计数、消息和状态。
3. ToolExecutor 的 prepare、超时、错误、输出验证。
4. Compactor 如何划分旧/新消息和做摘要回退。
5. MemoryWriter 的长期写入条件与候选合并。
6. Rubric/ Judge 如何从原始结果得到分数。

### 建议准备的演示

- 一个预算内推荐，能解释字段缺失和理由。
- 一个缺信息请求：询问 -> 使用 run_id 补充 -> 继续原 Run。
- 一个跨会话偏好或排除原因回忆，附用户隔离检查。
- 一个工具失败场景，展示错误回写和部分结果保留。
- 一个知识问答，展示引用与 no_match 的区别。
- 一个报告分歧：关键词规则失败但语义合格，或工具正确却回答不完整。

这组是建议演示流程，不代表本次已重新跑通。正式面试前用选定环境验证，区分真实外部服务和 Fake 演示。

### 不能放到简历里的过度表述

- “上线后用户满意度/成交率显著提升”：没有数据。
- “100% 准确记忆、绝对安全、零幻觉”：未被证明。
- “完整 MCP 平台/RAG MCP Server”：当前未实现。
- “BM25 + Dense + Rerank”：当前 RAG 未实现。
- “所有评分维度都使用风险和通勤”：当前推荐器两者仍缺失。
- “所有误写都被长期关键词挡住”：与实际正则不符。
- “分布式 exactly-once、自动恢复任何中断任务”：超出当前能力。
- “通过 P7 泛化验收、Context 策略最优”：与报告不符。
- “26/30 证明真实用户成功率 86.7%”：Judge 样本不能这样外推。
- “实验后业务质量从 56.7% 提升到 93.7%”：混淆规则口径、Judge 分数与前后改动。

### 后续改进优先级

1. 对 Judge 失败和随机通过样本做人工核对，盲化旧规则分并复评。
2. 针对 S07/S09/S14/S28 分别提出单因素修改并重跑保存输入，保留 before/after。
3. 为“只在某区”等表达补硬约束建模，保护 Task 自动放宽边界。
4. 扩大 Context 长对话与 Memory 远程 holdout，检查最新偏好覆盖旧信息。
5. RAG 增加适用范围/版本/无匹配案例，先定位失败再决定是否引入 Hybrid/Rerank。
6. 若对外公开部署，再补认证、严格 Policy、同步阻塞治理、可构建镜像及依赖初始化。

### 可点击的证据索引

| 主题 | 主要入口 |
| --- | --- |
| 项目范围与启动 | [README](D:/LLM/RentalMindAgentPy/README.md)、[pyproject](D:/LLM/RentalMindAgentPy/pyproject.toml) |
| Runtime | [loop](D:/LLM/RentalMindAgentPy/src/rentalmind/runtime/loop.py)、[state](D:/LLM/RentalMindAgentPy/src/rentalmind/runtime/state.py)、[reducer](D:/LLM/RentalMindAgentPy/src/rentalmind/runtime/reducer.py) |
| 消息协议 | [messages](D:/LLM/RentalMindAgentPy/src/rentalmind/runtime/messages.py)、[DeepSeek Adapter](D:/LLM/RentalMindAgentPy/src/rentalmind/llm/providers/deepseek.py) |
| 工具与 Policy | [executor](D:/LLM/RentalMindAgentPy/src/rentalmind/tools/executor.py)、[policy](D:/LLM/RentalMindAgentPy/src/rentalmind/runtime/policy.py) |
| 理解与计划 | [complexity](D:/LLM/RentalMindAgentPy/src/rentalmind/understanding/complexity.py)、[domain understanding](D:/LLM/RentalMindAgentPy/src/rentalmind/understanding/domain_understanding.py)、[compiler](D:/LLM/RentalMindAgentPy/src/rentalmind/planning/compiler.py) |
| Context | [assembler](D:/LLM/RentalMindAgentPy/src/rentalmind/context/assembler.py)、[compactor](D:/LLM/RentalMindAgentPy/src/rentalmind/context/compactor.py)、[summarizer](D:/LLM/RentalMindAgentPy/src/rentalmind/context/summarizer.py) |
| Memory | [policy](D:/LLM/RentalMindAgentPy/src/rentalmind/memory/policy.py)、[writer](D:/LLM/RentalMindAgentPy/src/rentalmind/memory/writer.py)、[extraction](D:/LLM/RentalMindAgentPy/src/rentalmind/memory/extraction.py)、[lifecycle](D:/LLM/RentalMindAgentPy/src/rentalmind/memory/lifecycle.py) |
| Embedding/RAG | [embeddings](D:/LLM/RentalMindAgentPy/src/rentalmind/memory/embeddings.py)、[chunking](D:/LLM/RentalMindAgentPy/src/rentalmind/knowledge/chunking.py)、[retriever](D:/LLM/RentalMindAgentPy/src/rentalmind/knowledge/retriever.py) |
| 推荐与 Workflow | [recommendation](D:/LLM/RentalMindAgentPy/src/rentalmind/domain/rental/recommendation.py)、[rental search workflow](D:/LLM/RentalMindAgentPy/src/rentalmind/domain/rental/workflows/rental_search.py) |
| MCP | [client](D:/LLM/RentalMindAgentPy/src/rentalmind/mcp/client.py)、[adapter](D:/LLM/RentalMindAgentPy/src/rentalmind/mcp/adapter.py)、[contract](D:/LLM/RentalMindAgentPy/docs/mcp-contract.md) |
| 恢复和 HTTP | [Redis stores](D:/LLM/RentalMindAgentPy/src/rentalmind/runtime/persistence/redis_store.py)、[main](D:/LLM/RentalMindAgentPy/src/rentalmind/api/main.py)、[HTTP contract](D:/LLM/RentalMindAgentPy/docs/http-api-contract.md) |
| 观测 | [trace](D:/LLM/RentalMindAgentPy/src/rentalmind/observability/trace.py)、[cost](D:/LLM/RentalMindAgentPy/src/rentalmind/observability/cost.py)、[prometheus](D:/LLM/RentalMindAgentPy/src/rentalmind/observability/prometheus.py) |
| 部署验收 | [compose](D:/LLM/RentalMindAgentPy/docker-compose.yml)、[check_container](D:/LLM/RentalMindAgentPy/scripts/check_container.py) |
| 策略评测契约 | [contract](D:/LLM/RentalMindAgentPy/docs/strategy-evaluation-contract.md)、[rubric](D:/LLM/RentalMindAgentPy/data/eval/strategy_quality_rubric_v1.json)、[matrix](D:/LLM/RentalMindAgentPy/data/eval/strategy_experiment_matrix_v1.json) |
| 策略实验结论 | [final report](D:/LLM/RentalMindAgentPy/docs/strategy-experiment-final-report.md)、[summary](D:/LLM/RentalMindAgentPy/data/eval/strategy/final_strategy_summary.json) |
| Judge 方法和结果 | [judge](D:/LLM/RentalMindAgentPy/src/rentalmind/evaluation/judge.py)、[说明](D:/LLM/RentalMindAgentPy/development/strategy-llm-judge.md)、[原始报告](D:/LLM/RentalMindAgentPy/data/eval/strategy/p0_deepseek_llm_judge.json) |

历史报告中的“下一步考虑 Judge”早于当前 Judge 实现，部分架构材料也有旧表述。发生冲突时，应回到具体源码与对应运行的原始报告，不把更新较晚的文档当成历史运行已经具备相同能力的证明。
