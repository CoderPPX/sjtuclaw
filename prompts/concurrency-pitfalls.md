# Agent Backend 并发坑与修复记录

这份记录总结 PydanticAI backend 重构和 Web UI streaming 调试中发现的并发问题。重点不是“加一把全局锁”，而是明确 owner、workspace、event loop、持久化和前端上下文的边界。

## 必须保持的并发不变量

- 不同 Chat/Session 可以并发运行。
- 同一个 owner 的 Run 必须串行。
- 共享同一 canonical Workspace 的 Session Run 必须串行。
- Chat 和 Session 的消息、stream、abort、附件和 UI 状态不能互相覆盖。
- 取消必须尽可能传播到 model、tool、subprocess，并在持久化完成后再刷新 UI。
- frontend 不直接暴露 PydanticAI 内部对象，只消费稳定的项目事件。

## 1. 全局消息 reducer 导致上下文切换丢消息

### 症状

Chat 生成中切换到 Session，再切回 Chat 时，user message、tool call 和 assistant 流式内容消失。

### 根因

最初 Web UI 只有一个全局 `messages` reducer。切换上下文时，`GET /chats/:id` 或 `GET /sessions/:id` 返回的服务端历史会覆盖本地 optimistic 消息。Run 尚未结束时，backend 还没有持久化完整 turn；后台 SSE 又因为页面当前不是该 owner 而被丢弃。

### 修复

- 消息按 `chat:<id>` / `session:<id>` 分桶。
- 后台 SSE 事件继续写入原 owner buffer，不要求 owner 当前可见。
- 正在运行的 owner 不使用滞后的服务端历史覆盖本地 buffer。
- `done.full_text` 用于校正最终 assistant 文本。

### 经验

只隔离 Run 和 AbortController 不够；所有会被 stream 更新的 UI 状态都必须按 owner 隔离，或者带明确的 owner/generation 检查。

## 2. abort 先关闭 SSE，造成旧历史覆盖新历史

### 症状

Abort 后上一轮 user message、tool call 或部分 assistant message 不保留。

### 根因

前端先调用 `AbortController.abort()`，导致 stream 的 `finally` 立即执行并刷新历史；此时 `/chat/abort` 还没有让 runner 完成取消和保存，GET 得到的是旧历史。

### 修复

- `RunRegistry` 为 ActiveRun 保存 completion event。
- `ConversationRunner.abortAndWait()` 取消 Run 后等待 lease 释放。
- `/chat/abort` 等待取消分支完成持久化后再返回。
- UI 优先等待 server abort；只有 backend 请求失败或超时才关闭浏览器 stream。

### 经验

“停止网络连接”和“完成业务取消”不是同一件事。历史刷新必须发生在业务取消完成之后。

## 3. 每次 Scheduler 触发都创建 event loop

### 症状

Scheduler 使用 `asyncio.run()` 调用共享 Pydantic runner，可能与 Web Run 共享 `asyncio.Lock`、Future、InteractionBroker 或 HTTP client，却运行在不同 event loop。

### 风险

- `asyncio.Lock` / `Future` 跨 loop 使用。
- `RunRegistry` 的 active map 跨线程访问。
- approval/ask 的 Future 属于另一个 loop。
- 同 owner 或同 workspace 的锁无法可靠协调。

### 修复

- Scheduler 线程只负责触发。
- Pydantic 任务通过 `run_coroutine_threadsafe()` 提交到绑定的 runtime loop。
- FastAPI lifespan 绑定 Web backend loop。
- CLI 绑定 Textual loop。
- Feishu/Pet 使用一个持久的 standalone loop，而不是每次请求新建 loop。
- loop 尚未绑定时任务进入 queued，不偷偷创建临时 loop。

### 经验

Event loop 不是资源隔离边界。需要跨 owner 的 Workspace/数据库协调时，必须共享同一协调层；需要强隔离时使用进程，而不是无约束地创建多个 loop。

## 4. 上下文切换异步响应乱序

### 症状

快速切换 Chat/Session 或连续点击多个 owner 后，旧请求可能覆盖新 mode、current id、model、permission 或页面状态。

### 根因

`switchContext()` 在 `await GET` 返回后直接写入 React state，没有请求 generation。

### 修复

- 使用 `contextSwitchSeqRef`。
- 只有最新 generation 的响应才允许提交上下文状态。
- 切换或删除 owner 时使旧 model/permission 请求失效。

### 经验

任何“读取后再发布状态”的异步 UI 操作都需要 request id、AbortController 或 owner/generation 校验。

## 5. 附件和上传回调串 owner

### 症状

切换上下文期间附件 GET 或上传完成，附件显示在另一个 Chat/Session 中。

### 根因

附件列表、staged attachments 和 upload progress 是全局状态；XHR 回调使用完成时的当前上下文，而不是请求开始时的 owner。

### 修复

- 附件加载验证 target owner 和 context generation。
- 上传回调捕获 `uploadKey`。
- 后台完成的上传消息写入原 owner buffer。
- 只有当前仍是该 owner 时才更新可见附件、preview 和 progress。

### 经验

异步回调必须捕获“请求归属”，不能读取回调执行时的全局 current context 作为归属。

## 6. model/permission 请求的旧响应覆盖新状态

模型 PATCH 和 permission mode dispatch 都可能在上下文切换或第二次操作之后返回。修复方式是为请求记录 owner key 和 generation；旧响应可以完成后端操作，但不能回写当前 UI 状态或 owner 列表。

## 7. 多 owner 历史刷新互相取消

单个全局 refresh AbortController 会让 Chat 的刷新取消 Session 的刷新。消息 buffer owner-scoped 后影响降低，但仍可能导致最终历史或 metadata 延迟。

修复方式是按 owner 保存 refresh controller：`refreshAbortControllers[ownerKey]`。

## 8. 删除后重启复活：持久化迁移也是状态竞争边界

删除 API 只删除 SQLite，而 startup migration 会再次读取 legacy JSON，导致删除的对话重启后复活。

修复方式：

- SQLite 写入 deletion tombstone。
- migration 跳过 tombstoned owner。
- repository-backed delete 同时清理 legacy JSON 和内存缓存。

这不是 asyncio 竞态，但属于“多个持久化来源之间的状态竞争”，必须按并发一致性处理。

## 当前实现的安全边界

- `RunRegistry` 使用 owner lock、workspace lease 和 capacity semaphore。
- Chat/Session 使用不同 owner key。
- Session 的 Workspace lease 覆盖完整 Run，而不是只覆盖单个 tool。
- subprocess 在 timeout/cancel 时负责终止进程组并释放资源。
- repository 使用 optimistic version 检查，避免 stale snapshot 静默覆盖历史。

## 尚需继续关注的风险

- 快速连续刷新 Chat/Session 列表仍可能出现旧列表响应覆盖新列表。
- `permMode`、model selection 等全局 UI state 未来应进一步改成 owner-scoped state。
- 多进程部署仍不支持；`RunRegistry` 和 `InteractionBroker` 是进程内的。
- repository version conflict 需要在 UI 层给出明确恢复路径，不能只显示通用失败。
- 需要浏览器级 E2E 测试覆盖“Chat 运行 → 切 Session → 切回 Chat → abort/完成”的完整时序。

## 验证方式

- RunRegistry：不同 owner 并行、同 owner 拒绝、同 workspace 串行、取消隔离。
- Pydantic runner：stream、tool call、approval、abort persistence。
- Gateway：SSE contract、abort route、repository-backed CRUD。
- Web UI：SSE parser、owner-scoped controller、message reducer、context generation guard。
- 全量 Python 测试和 Web UI bundle check 必须同时通过。
