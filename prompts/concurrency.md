# Session / Chat 并发方案

本文记录 SJTUClaw 中 `Session` 与 `Chat` 并发执行的目标、边界、Web UI 设计和分阶段落地方案。这里的并发不是把同一个会话拆成多个同时运行的 agent，而是允许不同 `Session` / `Chat` 作为不同 owner 同时运行；同一个 owner 内仍然串行，避免历史、审批和文件状态互相踩踏。

## 目标

1. `Session` 与 `Chat` 都可以作为独立 owner 运行。
2. 用户在 Web UI 中切换到其他 session/chat 时，原来的 LLM 流式生成不被中断。
3. 当前页面只展示当前 owner 的消息、运行状态和审批请求；后台 owner 的运行状态以 badge/提示呈现。
4. 同一个 owner 内仍然只允许一个 run，后续消息必须等当前 run 结束或 abort。
5. 第一阶段不引入 workspace 多实例，不改变 agent 的核心执行模型，只把 UI 与状态隔离做好。

## 当前后端事实

后端已经具备 owner 级串行基础：

- `GatewayServer` 的 `/chat/stream` 为每个请求开独立 worker thread 和 SSE queue。
- `AgentRuntime` 使用按 owner id 分组的 lock / abort event。
- `runStream` 负责 Session，`runChatStream` 负责 Chat。
- 不同 owner 可以并行；同一个 owner 会被 lock 串行化。
- abort 请求按 `session_id` / `chat_id` 定位 owner。

因此第一阶段不需要迁移到 C++，也不需要重写 runtime。主要风险在 Web UI：原先使用全局 `loading`、`streaming`、`pendingApproval`，导致一个 session 的运行态会阻塞所有 session/chat，并且切换后可能把旧 session 的 approval 显示在新 session 页面。

## Owner Key

前端统一使用 owner key 表示上下文：

```text
session:<session_id>
chat:<chat_id>
```

所有运行态都挂在 owner key 上，而不是挂在全局 App 上。

## Web UI 状态模型

新增 `runsByOwner`：

```js
{
  "session:abc": {
    status: "streaming" | "approval",
    mode: "session",
    ownerId: "abc",
    startedAt: 1234567890,
    pendingApproval: null | {
      approval_id,
      tool_name,
      arguments,
      risk_hint
    }
  },
  "chat:def": {
    status: "streaming",
    mode: "chat",
    ownerId: "def"
  }
}
```

当前页面派生：

```js
const currentKey = ownerKey(mode, currentId)
const currentRun = runsByOwner[currentKey] || null
const loading = !!currentRun
const streaming = currentRun?.status === "streaming"
const pendingApproval = currentRun?.pendingApproval || null
```

这样现有组件大多可以复用，但语义变成“当前 owner 是否运行中”，而不是“整个 Web UI 是否运行中”。

## 消息流处理

第一阶段采用轻量策略：

1. 发起请求时捕获 `runMode`、`runOwnerId`、`runKey`。
2. SSE 事件到达时，只有当当前页面仍然停留在同一个 `runKey`，才把 token/tool/image 写入可见 `messages`。
3. 如果用户切换走，后台 run 继续执行，但不把旧 owner 的流写入当前页面。
4. run 结束后刷新 session/chat 列表。
5. 如果 run 结束时用户已经切回该 owner，则重新读取该 owner 的完整消息，保证最终内容与持久化历史一致。

这避免了“旧 session 的 token 流进新 session 对话框”的严重错位。更完整的第二阶段可以增加 `messagesByOwner` 或 stream reattach，让后台 token 在切回时继续无缝显示；第一阶段先保证正确性和低复杂度。

## 审批处理

审批必须 owner-scoped：

- 当前 owner 有 `pendingApproval` 时，底部显示审批条。
- 非当前 owner 有审批时，不在当前对话框显示；只在左侧列表显示 `Approval` badge。
- Approve / Reject 操作只处理当前 owner 的 `pendingApproval.approval_id`。
- 审批结束后清掉该 owner 的 `pendingApproval`，run 状态回到 `streaming`，直到 SSE 结束。

注意：后端 `ApprovalManager` 如果还有全局 permission mode 或全局 pending UI 假设，后续应继续拆成 owner-aware。第一阶段先保证 Web UI 不把审批展示到错误上下文。

## 切换与 abort

- 切换 session/chat 不再因为当前 owner 正在运行而被禁用。
- 切换不会自动 abort 旧 owner。
- 发送按钮只管当前 owner：当前 owner idle 时是 Send，当前 owner running/approval 时是 Abort。
- 第一阶段只实现“abort 当前 owner”。后台 owner 的 abort 可以通过切回该 owner 后点击 Abort；后续可在列表右键菜单中加入 `Abort run`。

## 任务触发

Scheduled Task 运行后会写回所属 session/chat。Web UI 轮询任务状态时：

- 如果当前 owner idle，任务结束可以直接刷新当前消息。
- 如果当前 owner 正在运行，延迟刷新，避免把任务生成结果插入正在 streaming 的临时消息中。
- 后续若 task 也要流式展示，应复用同一套 `runsByOwner`，由 task run 生成 owner-scoped run 状态。

## 资源释放

Web UI 切换走后不主动释放旧 run，因为后台生成仍然需要完成或等待审批。run 结束后应清理：

- `runsByOwner[runKey]`
- 当前 owner 的 loading/streaming/approval 派生状态
- 过期 approval banner

后端 worker thread 在 SSE 结束后自然退出；前端不保留 reader/controller 引用时也应让状态可 GC。

## 风险与暂不处理项

1. 同一个 workspace 的不同 session 并发写文件仍可能冲突。第一阶段不解决 workspace 写锁；如果要支持高强度并发，需要引入 workspace-level write lock 或 per-session worktree。
2. Chat 不绑定 workspace，只允许纯对话、附件、Shuiyuan，因此并发风险低于 Session。
3. 当前阶段不做断线续传 / stream reattach。刷新页面会丢失正在显示的流式 token，但后端历史仍会在 run 完成后落盘。
4. 后台 approval 需要用户切回对应 owner 才能处理。后续可以做全局 approval tray。

## 分阶段实施

### Phase 1：Web UI owner-scoped run state

- 新增 `ownerKey(mode, id)`。
- 用 `runsByOwner` 替代全局 `loading`、`streaming`、`pendingApproval`。
- `send()` 捕获 owner，SSE 事件只更新匹配的当前页面。
- 切换 session/chat 不禁用。
- 左侧列表显示 `Running` / `Approval` badge。
- 审批条只展示当前 owner 的审批。

### Phase 2：后台消息缓存与重连

- 增加 `messagesByOwner` 或 stream snapshot。
- 切换回后台运行 owner 时展示已收到的 token，而不是等结束后刷新。
- 可选增加 `/chat/runs` 查询当前 active run。

### Phase 3：全局审批与 abort 面板

- 顶部或侧栏增加运行面板。
- 可看到所有 running / approval owners。
- 可对后台 owner 直接 approve/reject/abort。

### Phase 4：workspace 并发治理

- 同 workspace 多 session 写文件时加 workspace-level write lock。
- 或者为高并发 session 创建隔离 worktree / sandbox。
- 文件类工具、shell、attachment copy 都进入 workspace write gate。

## 验证清单

1. Session A streaming 时可以切到 Session B。
2. Session A streaming 时可以切到 Chat B。
3. 切换后旧 run 的 token 不会写进新页面。
4. 当前 owner 正在运行时，发送按钮显示 abort；其他 owner 运行不影响当前 owner 输入。
5. 旧 owner 有 approval 时，当前页面不显示错误 approval，左侧显示 `Approval` badge。
6. 切回旧 owner 后，可以处理该 owner 的 approval。
7. run 结束后左侧 badge 消失，session/chat 列表刷新。
8. 同一个 owner 内不允许重复发起 run。
