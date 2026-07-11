# Goal

实现 **安全、可恢复、协作式（Cooperative）Abort**，允许用户在运行过程中随时中止当前 Agent Run，但绝不能破坏 Session 状态，也不能影响后续继续对话。

## 设计原则

### 1. Abort 只中止当前 Run，不杀线程

禁止使用 `PyThreadState_SetAsyncExc`、强制结束线程、强制关闭 Python Runtime。Abort 的语义是中止当前 Agent Run、保留 Session、保留 Conversation、保证所有资源正确释放、用户可以立即开始下一次对话。

### 2. Session 必须保持一致性

任何时刻发生 Abort 都不能留下损坏的 Conversation。例如 ToolCall 不能直接结束，应保证最终变成 ToolCall → ToolResult(status="aborted") 或其他等价的 Aborted 标记。保证不存在孤儿 ToolCall、Session JSON 永远合法、Session 可恢复、后续 LLM 能正确理解上一轮发生了 Abort。

### 3. 协作式 Abort

整个 Runtime 使用协作式 Abort，而不是抢占式中断。Agent 在安全检查点检测 Abort 请求，并主动退出当前 Run。重点检查：Approval 等待阶段、Tool 执行前、Tool 执行完成后、下一轮 LLM 前、Agent Loop 每一轮开始。不要在任意位置异步打断 Python 执行。

---

## Runtime

为每个 Session 维护独立 Abort 状态。例如 `_session_abort_events: session_id → threading.Event`。新增 `runtime.abort(session_id)`，行为：设置对应 Event、不抢锁、不修改 Conversation、不立即写文件、不阻塞。Abort 本身应是一个轻量级操作。

---

## ApprovalManager

目前等待用户审批采用轮询，请改为 `Event.wait(timeout)` 而不是 `time.sleep(...)`。等待过程中持续检测 Abort，收到 Abort 后立即返回。

---

## Agent Loop

Agent Loop 应在多个安全点检查 Abort，包括新一轮开始、Tool 调用前、Tool 返回后、Continue 下一轮前。一旦发现 Abort 则停止继续推理、停止继续执行 Tool、写入 Aborted ToolResult（如需要）、Persist Session、正常退出 Run。

---

## Streaming LLM

对于正在 Streaming 的 LLM，不要采用危险方式强制终止 HTTP 请求。优先保持当前实现稳定。允许当前 Streaming 自然结束，然后不继续执行 Tool、不进入下一轮、在下一个安全检查点结束 Run。后续如果底层 SDK 支持安全取消 Streaming 可在未来优化，但当前版本优先保证稳定性。

---

## Gateway

新增 `POST /chat/abort`。请求 `{"session_id": "..."}`。行为：Gateway → runtime.abort(session_id) → `{"ok": true}`。

---

## Web GUI

将当前 Stop 按钮真正实现。点击 Stop → POST /chat/abort。之后 Streaming 自然结束、UI 更新消息、Stop 恢复为发送按钮、用户可以立即继续下一轮对话。

---

## 安全要求

Abort 后必须保证：Session Lock 不泄露、Thread 正常退出、Session JSON 永远合法、不产生孤儿 ToolCall、不影响其他 Session、不影响下一次对话、Runtime 能长期稳定运行。

---

## 实现要求

请先分析现有 Runtime、Gateway、ApprovalManager、Agent Loop 的实现，再设计最小侵入式修改方案。优先复用已有代码，避免重复实现。如果发现更合理的抽象，请适当重构，但不要改变现有架构风格。实现完成后请进行完整自测，包括：1. Streaming 时 Abort 2. Approval 等待时 Abort 3. Tool 执行前 Abort 4. Tool 执行后 Abort 5. Session 持久化检查 6. 连续多次 Abort 7. Abort 后立即开始下一轮对话 8. 多 Session 并发情况下 Abort 单个 Session。