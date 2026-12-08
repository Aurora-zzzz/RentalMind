# 阶段 6：Session/Event 持久化和多轮恢复

## 这一阶段解决什么问题

阶段 5 以前，Runtime 的 `RunState` 和 Event Log 只在 Python 进程内。进程重启后，Memory 还可能存在，但 Runtime 不知道之前的模型调用、工具结果和等待原因。

本阶段把运行状态拆成三层：

1. Event Log：唯一事实来源，记录每次状态变化；
2. RunState：Reducer 根据事件得到的当前状态；
3. Session Snapshot：RunState 的可恢复快照，用来减少重放时间。

Redis 只保存 Runtime 的事件、快照和索引；Chroma/Redis Memory 仍然只负责四层记忆，不负责恢复 Run。

HTTP Runtime 启动时会扫描可见 Run：`WAITING_USER` 保留等待状态；上次进程遗留的 `RUNNING` Run 追加 `RunTerminated(process_restart_recovery)`，避免重复执行未知是否成功的工具调用。

## 文件作用

`src/rentalmind/runtime/persistence/contracts.py`

定义 SnapshotStore、ActiveRunStore 和幂等存储的接口。Runtime 只依赖接口，不依赖 Redis。

`src/rentalmind/runtime/persistence/models.py`

定义 SessionSnapshot。它包含 RunState、事件序号、schema 版本和状态哈希。

`src/rentalmind/runtime/persistence/codec.py`

负责 RunState 与 JSON 之间的转换，并计算稳定状态哈希。这样 Redis 适配器不会自己拼接状态。

`src/rentalmind/runtime/persistence/in_memory.py`

提供测试用的内存实现。它让单元测试不需要启动 Docker。

`src/rentalmind/runtime/persistence/redis_store.py`

提供真实 Redis Event Log、Snapshot、活动 Run 索引、Run 锁和 HTTP 重试幂等存储。

`src/rentalmind/runtime/loop.py`

增加 `Runtime.resume()`。它读取 Snapshot 和 Event Log，只允许从 `WAITING_USER` 恢复，并继续调用原有主循环。

`src/rentalmind/runtime/reducer.py`

增加 `RunResumed` 状态转换：`WAITING_USER -> RUNNING`。

`src/rentalmind/api/main.py`

让 `/v1/chat` 根据是否携带 `run_id` 区分新建 Run 和恢复 Run，并提供 `GET /v1/runs/{run_id}`。

`src/rentalmind/api/lifecycle.py`

在 HTTP 默认装配中复用现有 Redis，创建 Runtime 持久化组件。

## 一次多轮请求的完整过程

```text
第一次请求
  -> 新建 Run
  -> 模型返回 ask_user
  -> 追加 RunWaitingForUser
  -> 保存 Snapshot
  -> 返回 run_id + waiting_user

用户补充信息
  -> 携带同一个 run_id
  -> 读取 Snapshot
  -> 重放后续 Event
  -> 追加 RunResumed
  -> 追加新的 UserMessageAppended
  -> 继续原模型/工具循环
  -> completed 或再次 waiting_user
```

## 为什么不能自动恢复 RUNNING

如果进程在工具调用已经发出、但结果尚未写入 Event Log 时退出，系统无法知道工具到底成功还是失败。直接重放可能造成重复副作用。因此当前安全策略是：只自动恢复 `WAITING_USER`；重启时处于 `RUNNING` 的 Run 不自动重放未知工具调用。

## 验收重点

- 同一个 `run_id` 可以跨 Runtime 实例继续；
- 恢复后事件序号继续递增，不重复创建 Run；
- 错误用户或错误 Session 不能恢复；
- 已完成 Run 不能再次恢复；
- Snapshot 损坏时可以从 Event Log 重建；
- 同一 Session 存在等待 Run 时，不带 `run_id` 的新请求返回 409；
- HTTP 重试带相同 `request_id` 时返回原响应，不重复执行。
