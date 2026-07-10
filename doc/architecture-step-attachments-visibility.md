# 架构说明：附件可见性与模型读取（attachments-visibility）

> 对应修复：附件对话记录持久化可见 + 模型用 `read_attachment` 读取附件而非 `search_file`/`list_dir`。

## 1. 附件的两条上下文通路

一次会话中，附件（web 上传 / `/file` / 粘贴 / 拖拽）通过 **两条独立通路** 进入 LLM 上下文，互补：

### 1.1 持久化呈现（once-only，进对话历史）
- **责任方**：`ContextBuilder.presentNewAttachments(session)`（从 `build()` 抽出）。
- **时机**：`AgentRuntime._prepare` 在 `addMessage(UserMessage)` **之前**调用，使呈现按时间顺序落在用户消息之前。
- **内容**：`[Attachment id=<id>] <filename> (<size> bytes, <mime>, source=..., path=...)`；若 `size ≤ _INLINE_SIZE_CAP`(12000) 且为文本 MIME，则内联内容到代码块；否则追加 `内容未内联。读取此文件请调用 read_attachment 工具，参数 attachment_id=<id>。`
- **生命周期**：以 `SystemMessage` 写入 `session.conversation`，用 `session.presented_attachment_ids` 追踪，**仅呈现一次**。参与压缩（像普通历史一样），由 `SessionStore` 持久化，跨重启保留。
- **前端可见**：GET `/sessions/{id}` 以 `type:"system"` 返回；前端 `Step` 渲染 `content` 以 `[Attachment id=` 开头的 system 消息为附件记录卡片。

### 1.2 常驻清单（ephemeral，每轮重建）
- **责任方**：`ContextBuilder.build()`（memory 之后、selected skill 之前注入）。
- **内容**：`[Attachments]` 块，每附件一行 `- [Attachment id=<id>] <filename> (<size>, <mime>, source=...) - 调用 read_attachment(attachment_id=<id>) 读取内容`。无附件则不注入。
- **生命周期**：**ephemeral**--只加入当轮返回的 `messages` 列表，**不**写入 `session.conversation`、**不**持久化、**不**参与 once-only、**不**受 recent-turns 窗口限制、**不**扰动 `compacted_up_to`。每轮 build 重建。
- **作用**：即使持久化呈现被压缩挤出 recent 窗口，模型仍始终知道有哪些附件、它们的 id、以及如何读取--防止长对话中"模型失忆后退回 search_file/list_dir"。

## 2. 为什么两条通路

| 通路 | 内联内容？ | 持久化？ | 受压缩影响？ | 目的 |
|------|-----------|---------|------------|------|
| 持久化呈现 | 小文件内联 | 是（进对话） | 是 | 免工具调用直接给内容；参与压缩控制上下文增长；前端可见 |
| 常驻清单 | 否（仅元数据） | 否 | 否 | 始终告知模型附件 id + 读取方式，防失忆 |

持久化呈现负责"一次内联小文件内容 + 参与压缩"；常驻清单负责"始终告知存在性与读取入口"。二者不冲突：持久化呈现的 once-only 语义作用于"是否把完整呈现写入对话"，常驻清单每轮重建不入对话，不违反 once-only。

## 3. 排序修正

修复前：`_prepare` 先 `addMessage(UserMessage)` 再 `build()`，`build` 内追加呈现 -> 呈现落在用户消息**之后**。
修复后：`_prepare` 在加用户消息**前**调 `presentNewAttachments` -> 呈现按时间顺序在用户消息之前。仍是 `conversation.addMessage`（append），**不插入非末尾位置**，因此不扰动 `compacted_up_to` 压缩索引。

## 4. 模型行为引导（system_prompt.md）

`config/system_prompt.md` 新增"附件"段落，告知模型：
- `[Attachment id=...]` 块 = 用户附加的文件；其后代码块 = 已内联内容，直接用。
- 未内联则调 `read_attachment(attachment_id=<id>)`。
- **对已附加文件优先 `read_attachment`，而非 `search_file`/`list_dir`**（后两者浏览工作区，是另一回事）。

配合非内联呈现里的显式 `read_attachment` 提示 + 常驻清单的读取入口，模型不再把附件误当作工作区文件去搜索。

## 5. 前端渲染

`Step` 组件新增 `type==="system"` 分支：
- 仅当 `content.startsWith("[Attachment id=")` 时渲染为附件记录卡片（`.attach-record`：📎 filename + `.attach-record-meta`：size · mime · source），用 regex 解析首行。
- 其余 system 消息（如 `[Memory]`，本就不持久化进对话）`return null`。
- "📎 Uploaded" 临时气泡（`dispatchMsg add-uploaded`）保留用于上传即时反馈；重载后由持久化呈现卡片提供 durable 记录。

## 6. 不变项

`AttachmentRouter` / `AttachmentStore` / `AttachmentIndex` / `FileCommands` / `LocalFileReader` / `SessionStore` / `read_attachment` 工具均未改动--持久化与路由本就正确。`presentNewAttachments` 是从 `build` 抽出的纯重构 + 调用点前移。
