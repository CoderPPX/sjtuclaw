# API 参考：附件可见性与模型读取（attachments-visibility）

> 对应修复：附件对话记录持久化可见 + 模型用 `read_attachment` 读取附件。

## ContextBuilder（`agent/context/ContextBuilder.py`）

### `presentNewAttachments(session: Session) -> None`
呈现每个**尚未呈现**的附件一次，以 `SystemMessage` 写入 `session.conversation`，并登记到 `session.presented_attachment_ids`。
- **何时调用**：`AgentRuntime._prepare` 在 `addMessage(UserMessage)` **之前**调用（run/runStream 共享），使呈现先于用户消息。
- **幂等**：已在 `presented_attachment_ids` 中的附件跳过；二次调用不重复呈现。
- **无附件服务**：`_attachment_service is None` 时直接返回。
- **副作用**：写 `session.conversation`（持久化）、`session.markAttachmentPresented`。

### `_attachmentPresentation(a, session_id: str) -> str`
构造单个附件的呈现文本（`presentNewAttachments` 内部调用）。
- 首行：`[Attachment id=<id>] <filename> (<size> bytes, <mime>, source=<src>[, path=<path>])`。
- 内联分支（`size ≤ 12000` 且文本 MIME 且内容可读）：追加代码块 ``` ... ```。
- **非内联分支**（过大/二进制/内容缺失）：追加
  `内容未内联。读取此文件请调用 read_attachment 工具，参数 attachment_id=<id>。`

### `build(session: Session) -> list[BaseMessage]`
拼装 LLM 上下文。顺序：system_prompt -> soul -> skill index -> memory -> **`[Attachments]` 清单** -> selected skill -> summary -> recent turns。
- **`[Attachments]` 清单**（新增，ephemeral）：当 `_attachment_service` 有附件时注入一个 `SystemMessage`，内容：
  ```
  [Attachments]
  - [Attachment id=<id>] <filename> (<size> bytes, <mime>, source=<src>) - 调用 read_attachment(attachment_id=<id>) 读取内容
  ```
  无附件则不注入。**不**写入 `session.conversation`、不持久化、每轮重建。
- **不再**在此呈现附件（呈现职责移至 `presentNewAttachments`）；recent turns 会包含已写入对话的呈现。

### 常量
- `_INLINE_SIZE_CAP = 12000`：内联文本内容的字节上限。
- `_TEXT_MIME`：内联的 MIME 前缀集合（`text/`、`application/json`、`application/xml`、`application/javascript`、`application/x-yaml`、`application/x-sh`，及 `+xml`/`+json` 后缀）。

## AgentRuntime（`agent/runtime/AgentRuntime.py`）

### `_prepare(session_id, user_message, skill_name)`
共享前置（run/runStream）。改动：在 `session.conversation.addMessage(UserMessage)` **之前**调用 `self._context_builder.presentNewAttachments(session)`，使附件呈现先于用户消息。

## 前端 `Step` 组件（`app/webgui/index.html`）

### `type === "system"` 分支（新增）
- 守卫：仅当 `msg.content.startsWith("[Attachment id=")` 渲染；否则 `return null`。
- 解析首行 regex：`/^\[Attachment id=[^\]]*\]\s+(.+?)\s+\((\d+)\s*bytes,\s*([^,]+),\s*(.+)\)$/`
  - 捕获组：`1`=filename、`2`=size、`3`=mime、`4`=source[, path]。
- 渲染：`<div className="attach-record"><span className="attach-record-name">📎 {filename}</span><span className="attach-record-meta">{size} bytes · {mime} · {source}</span></div>`，外层复用 `step step-user` 结构。
- 解析失败时 filename 回退为去掉 `[Attachment id=...]` 前缀的首行，meta 为空。

### 新增 CSS 类
- `.attach-record`：flex 行，petrol 色，13px。
- `.attach-record-name`：600 字重。
- `.attach-record-meta`：等宽 10px，muted 色。

## system_prompt.md（`config/system_prompt.md`）

新增"附件"段落（中文），要点：
- `[Attachment id=<id>] <filename> (...)` 块 = 用户附加文件；后跟代码块 = 已内联，直接用。
- `[Attachments]` 块 = 当前会话所有附件清单。
- 未内联 -> 调 `read_attachment(attachment_id=<id>)`。
- **对已附加文件优先 `read_attachment`，而非 `search_file`/`list_dir`**。

## 未改动接口（仍生效）
- `AttachmentRouter`：`POST /attachments`、`GET /attachments`、`GET /attachments/{id}`、`DELETE /attachments/{id}`。
- `AttachmentIndex`（`AttachmentService` 实现）：`createAttachment`/`list`/`get`/`loadContent`/`delete`，持久化到 `data/sessions/<sid>/attachments/`（字节）+ `index.json`（元数据）。
- `read_attachment` 工具（`agent/tools/WorkspaceTools.py:ReadAttachmentTool`，注册于 `app/runtime/__init__.py:132`）：`attachment_id` 入参，返回文本内容；PDF/DOCX/XLSX 经 `DocumentParser` 解析为文本（构造器 `ReadAttachmentTool(attachment_service, document_parser=None)`），其他二进制返回摘要。
- `FileCommands.buildFileCommands`：`/file <path>` -> 读文件 -> `createAttachment(source=file_command, original_path=path)`。
