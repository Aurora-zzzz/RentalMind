# Agentic Task Contract

**状态：已实现第一版有界租房任务。**

## 1. Task 与 Run 的区别

- `Run` 是一次 Runtime 执行，拥有自己的消息、工具回合、预算和终止状态；
- `AgenticTask` 是跨多个 Run 的用户目标，拥有目标、约束、候选引用、观察、反馈和完成条件。

RunState 只保存 `task_id` 引用，不复制 TaskState 的约束事实。TaskStore 保存 TaskState，Runtime 是唯一接受 Task 转移的组件。

## 2. 租房任务状态

```text
CREATED -> ACTIVE -> WAITING_USER
                  -> COMPLETED
                  -> FAILED
                  -> CANCELLED
```

一个处于 `WAITING_USER` 的 Run 可以用 `run_id` 恢复；一个已完成但仍可继续讨论的任务可以用 `task_id` 创建新的 Run。两种恢复都不会创建重复任务。

## 3. 自主性边界

主模型可以选择：

- 调用已注册的租房能力；
- 返回 `update_task`，选择当前 Workflow 给出的合法调整；
- 询问用户；
- 比较候选或直接形成方案。

Runtime 负责：

- 能力解析和参数校验；
- Task Patch 校验；
- 搜索轮次、调整次数和 Run 预算；
- 事件追加和 Task Snapshot 持久化；
- 继续、等待、完成或终止。

Task 和 Workflow 不得调用 `ToolExecutor`、创建第二个 Runtime、维护另一套消息历史或直接修改 RunState。

## 4. 任务恢复

HTTP 语义如下：

- 无 `run_id`、无 `task_id`：创建普通 Run；
- 带 `run_id`：恢复 `WAITING_USER` Run；
- 带 `task_id`：创建新 Run 并继续已有 Agentic Task。

`session_id` 和 `user_id` 必须与 Task 所属身份一致。Redis 模式使用 `rentalmind:runtime:task:<task_id>` 保存任务投影，Run Event Log 记录任务启动、观察、调整和完成事件。

## 5. 当前范围

当前任务是前台、有界、可恢复的租房任务，不是后台队列。它可以搜索、观察结果、有限调整、重新搜索、比较并接收用户反馈，但不会无限运行，也不会自动修改明确的硬约束。
