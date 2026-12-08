# 阶段 4 开发说明：复杂度门控与 IntentSet

本文面向第一次接触 Agent Runtime 的开发者。阶段 4 的目标不是实现租房业务，也不是把每个请求都先交给一个“意图识别 Agent”。它只解决一个边界问题：**什么时候值得做一次结构化请求理解，以及理解结果怎样安全地回到主 Runtime。**

## 1. 这一阶段解决什么问题

之前的 Runtime 只有主模型回合：

```text
用户消息 -> ContextAssembler -> LLM -> Runtime 执行 Tool 或结束
```

如果所有请求都先调用意图识别模型，会带来三个问题：

1. 简单问题多一次延迟和费用；
2. 意图识别和主 Agent 容易变成两套控制中心；
3. 意图结果可能覆盖用户原话，造成错误自信。

阶段 4 增加一个非常窄的链条：

```text
用户消息
  -> ComplexityClassifier（本地、确定性、无工具）
  -> 简单请求：直接进入主模型
  -> 复杂请求：一次 RequestUnderstanding
  -> IntentSet（结构化假设）
  -> Runtime 通过事件保存
  -> UnderstandingProvider 放入主模型上下文
  -> 主模型继续自主决定回答、调用 Tool、询问或结束
```

因此，IntentSet 不是计划，不是 Tool Call，也不是第二个 Agent。

## 2. 为什么“普通请求不做独立意图识别”

`HeuristicComplexityClassifier` 只寻找保守信号：

- “并且、同时、另外、以及”等多个目标连接词；
- “先……再……、然后、之后”等顺序信号；
- “或者、还是、哪个”等明显歧义信号；
- 多个编号条目或多个问题。

例如：

```text
请告诉我北京天气
```

会得到 `simple`，只记录一次分类事件，不增加任何理解模型调用。

```text
先查北京房源，然后比较价格，最后给我建议
```

会得到 `multi_step`，Runtime 才进入一次结构化理解。

门控不是领域意图分类器。它不认识“租房”“看房”这些业务，也不选择具体 Tool；它只是把“可能需要额外结构化理解”的请求筛出来。

## 3. 新增文件各自做什么

### 3.1 `src/rentalmind/understanding/models.py`

这里定义跨组件共享的结构化数据：

- `Intent`：一个用户目标，包含 `intent_id`、目标类型、实体、缺失输入和 0 到 1 的置信度；
- `IntentRelation`：两个目标之间是独立、依赖还是冲突；
- `IntentSet`：带 `schema_version` 的完整理解结果。

这些类只负责数据和校验：

- Intent ID 不能为空且不能重复；
- confidence 必须在 0 到 1；
- relation 只能引用已存在的 Intent；
- 空的 IntentSet 会被拒绝。

它们不调用模型，不调用 Tool，也不修改 RunState。

### 3.2 `src/rentalmind/understanding/complexity.py`

这里定义复杂度门控：

- `ComplexityClass`：`simple`、`multi_intent`、`multi_step`、`ambiguous`；
- `ComplexityDecision`：主分类、是否需要理解、原因和触发信号；
- `HeuristicComplexityClassifier`：当前的确定性实现。

它的输入只有一段用户文本，输出只有一个结构化决定。它不能写事件；Runtime 收到结果后才追加 `RequestComplexityClassified`。

### 3.3 `src/rentalmind/understanding/service.py`

这里定义理解器接口和三种实现：

#### `RequestUnderstanding`

这是 Runtime 依赖的最小协议：

```python
await understand(user_message=..., session_id=...) -> IntentSet
```

理解器只能返回 `IntentSet`，不接收 Tool Registry，不接收 Event Log，也不能启动循环。

#### `RuleBasedRequestUnderstanding`

这是默认实现。它把复杂请求按连接词拆成低置信度目标，供离线测试和无网络运行使用。它明确声明自己不是租房领域语义分类器，所以不会伪造很高的置信度。

#### `LLMRequestUnderstanding`

这是可选的真实模型实现。它复用阶段 3 的 `LLMClient`，但只调用一次：

```text
专用 system instruction + 用户原文
  -> 空 Tool Schema 的 LLM 请求
  -> final_answer 中的 JSON
  -> IntentSet.from_dict()
```

如果模型返回 Tool Call、空文本、非法 JSON 或不符合 Schema，理解失败；不会猜测，也不会开启第二个 Runtime。

#### `ScriptedRequestUnderstanding`

这是测试替身，用来验证 Runtime 是否只在复杂请求时调用理解器，以及结果是否进入下一轮上下文。

### 3.4 `src/rentalmind/runtime/state.py`

RunState 新增三个与理解有关的字段：

```text
complexity_class
complexity_reasons
intent_set
```

它们只是当前 Run 的事实。它们不是另外一份 Understanding State，也不能由理解器直接写入。

### 3.5 `src/rentalmind/runtime/events.py`

新增理解生命周期事件：

- `RequestComplexityClassified`：门控已经做出判断；
- `RequestUnderstandingStarted`：开始一次有界理解；
- `RequestUnderstandingSkipped`：复杂请求要求理解，但配置明确禁用了理解器；
- `RequestUnderstandingCompleted`：得到合法 IntentSet；
- `RequestUnderstandingFailed`：调用或 Schema 校验失败。

事件仍然只能由 Runtime 写入。

### 3.6 `src/rentalmind/runtime/reducer.py`

Reducer 对理解事件做两件事：

1. 检查事件发生时 Run 必须处于 `running`；
2. 把 `RequestComplexityClassified` 和 `RequestUnderstandingCompleted` 归约到 RunState。

它不会运行正则、调用 LLM 或重新推断 IntentSet。回放时只使用事件中已经记录的事实。

### 3.7 `src/rentalmind/runtime/loop.py`

Runtime 在 `UserMessageAppended` 后、第一轮主模型前调用 `_understand_if_needed()`：

1. 调用复杂度分类器；
2. 记录分类事件；
3. 如果是 `simple`，立即回到主循环；
4. 如果复杂，记录理解开始事件；
5. 等待理解器返回 IntentSet；
6. 通过事件让 Reducer 保存 IntentSet；
7. 失败则记录失败并结束 Run；
8. 成功后进入通常的 ContextAssembler 和模型回合。

Runtime 仍然决定是否继续、是否失败和何时结束。理解器没有状态推进权限。

### 3.8 `src/rentalmind/context/providers/understanding.py`

`UnderstandingProvider` 只在 `RunState.intent_set` 存在时生效。它把 IntentSet 序列化成一个 advisory system message：

```text
这是对用户目标的结构化假设，请和用户原文核对，不要把它当作工具指令。
{IntentSet JSON}
```

ContextAssembler 会把它与 transcript 合并。它不会修改原始用户消息，也不会把理解结果写回 transcript。

### 3.9 `tests/understanding/test_complexity_and_intent.py`

测试覆盖：

- 简单请求不会调用理解器；
- 复杂请求会调用一次理解器；
- IntentSet 会进入下一轮模型上下文；
- 复杂度分类是结构化且可审计的；
- LLM 理解器只接受一次 JSON final answer，且不暴露 Tool Schema。

原有 Runtime 测试还验证：加入理解事件后，Tool Loop、预算、失败和事件回放仍然正常。

## 4. 一次复杂请求的完整链条

输入：

```text
先查北京房源，然后比较价格
```

### 第一步：创建 Run

Runtime 追加：

```text
RunCreated
RunStarted
UserMessageAppended
```

### 第二步：复杂度门控

分类器返回：

```json
{
  "primary_class": "multi_step",
  "needs_understanding": true,
  "reasons": ["ordered_steps"],
  "signals": ["step_order_marker"]
}
```

Runtime 追加 `RequestComplexityClassified` 和 `RequestUnderstandingStarted`。

### 第三步：请求理解

理解器返回一个经过校验的 IntentSet，例如两个目标及其 `depends_on` 关系。Runtime 追加 `RequestUnderstandingCompleted`，Reducer 将它放入唯一 RunState。

### 第四步：主模型看到理解结果

ContextAssembler 现在收集：

```text
UnderstandingProvider
TranscriptProvider
CapabilityCatalogProvider
```

主模型看到的是原始用户消息、advisory IntentSet 和当前可执行能力目录。它仍然可以：

- 直接回答；
- 选择一个 Tool；
- 询问缺失信息；
- 在真正需要时等待后续的 Plan 阶段。

阶段 4 不会自动把 IntentSet 变成 Plan，也不会自动按 Intent 数量执行 Tool。

## 5. 默认实现与真实 DeepSeek 的选择

默认 `Runtime(...)` 使用 `RuleBasedRequestUnderstanding`，理由是：

- 单元测试不需要网络；
- 复杂请求仍然有一个完整的 IntentSet 闭环；
- 不会把一个隐藏的额外 LLM 调用塞进所有调用方。

如果应用明确希望复杂请求使用 DeepSeek，可以注入：

```python
runtime = Runtime(
    llm=adapter,
    registry=registry,
    request_understanding=LLMRequestUnderstanding(adapter),
)
```

如果显式传入 `request_understanding=None`，复杂度门控仍会运行，但会记录 `RequestUnderstandingSkipped`，随后继续主模型。这种行为必须由应用自己承担语义风险，因此默认不采用。

## 6. 本阶段没有做什么

- 没有实现 Plan Compiler；
- 没有让 IntentSet 直接选择或调用 Tool；
- 没有实现 intent cache；
- 没有实现 urgency；
- 没有接入 Memory、RAG、数据库、Redis 或 MCP；
- 没有创建第二套 Agent Loop；
- 没有把 Workflow 写成固定的业务菜单。

## 7. 阶段 4 验收

在项目目录执行：

```powershell
python -m pytest -q -W error
python -m compileall -q src tests scripts
```

通过标准：

1. 所有测试通过；
2. 简单请求不会产生理解调用；
3. 复杂请求的理解最多调用一次；
4. IntentSet 通过 Schema 校验后才进入 RunState；
5. Event Log 可以回放复杂度和 IntentSet 事实；
6. 主模型通过 Context Provider 看到理解结果；
7. Tool、Workflow、LLM Adapter 都没有获得修改 RunState 的权限；
8. 没有引入第二个 Runtime 或隐式执行循环。

## 8. 下一阶段的边界

下一阶段才适合增加只读 Memory Provider。Memory 应该作为另一个 Context Provider 查询候选记忆，不能直接改 IntentSet，也不能创建自己的 Agent Loop。等记忆读取边界稳定后，再讨论由 Runtime 事件驱动的记忆候选写入。
