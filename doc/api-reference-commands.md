# API 参考：统一 Slash Command 框架（Runtime 层）

所有前端共用的 `/` 命令系统。Runtime 负责命令注册、模糊搜索、参数解析、自动补全、
路径补全与命令分发（输出统一 Intent）；Gateway 负责本地文件系统访问与 HTTP RPC；
前端只负责展示补全、调用 Runtime、响应 Intent 并完成各自平台的交互。

依据：README §2.5 + 汇总#3（`/session` 等内部命令由 runtime 处理，不发给 LLM）。
约束：Runtime 不依赖任何 UI；所有本地文件系统访问通过 Gateway；不允许重复实现
Session 创建业务逻辑。

## 分层

| 层 | 职责 | 不负责 |
|----|------|--------|
| Runtime (`app/runtime/commands/`) | 命令注册/搜索/解析/补全/分发/Intent | GUI、Dialog、CLI Prompt、文件系统 |
| Gateway (`gateway/`) | `LocalDirectoryLister`（唯一 FS 访问）+ `/commands` RPC | 命令业务逻辑 |
| Frontend（Web / 未来 CLI） | 展示补全、调用 Runtime、响应 Intent、平台交互 | 命令逻辑、直接访问 FS |

依赖方向：Gateway → Runtime 单向。Runtime 的 `PathCompleter` 依赖 `DirectoryLister`
协议，具体实现 `LocalDirectoryLister` 由 Gateway 在 bridge（组合根）注入。

## Runtime 公开类（`app/runtime/commands/`）

### `CommandRegistry`
- `register(cmd: SlashCommand)` / `registerAll(cmds)`：注册命令。
- `listCommands() -> list[CommandInfo]`：全部命令的序列化描述。
- `search(q: str) -> list[CommandInfo]`：模糊匹配（名称 + 别名 + 描述）。
- `complete(input: str, cursor: int | None = None) -> CompletionResult`：自动补全
  （命令名 / flag 名 / flag 值，如 `--workspace` 的目录补全）。
- `dispatch(input: str) -> CommandOutcome`：解析并分发，返回 Intent / result / error。

### `SlashCommand`
- `name`：完整调用路径（不含 `/`，如 `"session new"`）。
- `description`、`params: list[CommandParam]`、`aliases`、`resolve(parsed) -> CommandOutcome`。
- `info() -> CommandInfo`。

### `CommandParam`
- `name`、`flag`（如 `"--workspace"`；位置参数 `flag=""`）、`type`（`string`/`path`/`int`）、
  `required`（软提示，仅文档/补全用）、`description`、`completer: Completer | None`。
- **注意**：`required` 不是硬校验。硬校验在 Intent 执行层（如 `POST /sessions` 对缺失
  workspace 返回 400）。`/session new` 的 `--workspace` 因此**不**设 required，无参
  时产出 `CreateSessionIntent(None,None)` 以触发对话框兜底。

### Intent（统一命令执行请求）
Runtime 只解析 + 产出 Intent，前端决定如何完成交互：

| Intent | 命令 | 前端执行（复用已有 REST） |
|--------|------|--------------------------|
| `CreateSessionIntent(workspace, name)` | `/session new [--workspace P] [--name T]` | 有 workspace→`POST /sessions`；无→打开 `WorkspaceDialog`（预填 name） |
| `ListSessionsIntent()` | `/session list` | `GET /sessions` 刷新侧栏 |
| `SwitchSessionIntent(session_id)` | `/session switch <id>` | `GET /sessions/{id}` 切换 |
| `RenameSessionIntent(session_id, title)` | `/session rename <id> <title>` | `PATCH /sessions/{id}` |
| `DeleteSessionIntent(session_id)` | `/session delete <id>` | `DELETE /sessions/{id}` |

### `CommandOutcome`
- `kind="intent"` + `intent`：前端履约。
- `kind="result"` + `result`：可直接用的结果（未来 `result`-返回型命令）。
- `kind="error"` + `message`：解析/分发失败。
- `resolve` 统一返回 `CommandOutcome`，因此 result-返回型命令无需后续改造契约。

### `CompletionResult`
- `kind`：`commands` / `values` / `none`。
- `items: list[Completion]`（`label`/`insert`/`detail`）。
- `replace_from`：原输入中替换起点（前端 `input.slice(0, replace_from) + insert`）。

### `PathCompleter`（`Completer` 实现）+ `DirectoryLister`（协议）
- `PathCompleter(lister, home_dir, cwd, dirs_only=True)`：`~`/相对/绝对路径、保留 `~` 前缀、
  OS 分隔符感知（`/` 与 `\`）。`dirs_only=True`（默认，`--workspace` 仅目录）；`dirs_only=False`
  用于 `/file`（补全文件，文件不加尾分隔符）。**故意 FS-wide**：创建会话/`/file` 读取用户自选
  须遍历真实文件系统；会话内 tool 路径仍由 `PathResolver` 沙箱化——不要给创建期补全
  加沙箱。`~user` 不展开（无 passwd 查询），返回空。
- `DirectoryLister.listEntries(path) -> list[tuple[str, bool]]`：返回子项 `(name, is_dir)`（目录+文件），
  由 PathCompleter 按 `dirs_only` 过滤。Runtime 只依赖此协议；`LocalDirectoryLister`（Gateway）是唯一具体实现。

## Gateway HTTP RPC（`gateway/CommandRouter.py`，前缀 `/commands`）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/commands/search?q=` | 模糊搜索命令；空 q 返回全部 |
| GET | `/commands/complete?input=&cursor=` | 自动补全 → `CompletionResult` |
| POST | `/commands/dispatch` | body `{input, session_id?}` → `CommandOutcome` |

前端的所有 `/` 输入必须经此 RPC，不得在前端维护命令列表或逻辑。`session_id` 为当前会话，
供会话级命令（`/compact`、`/skill usage`、`/skill <task>`）使用；其余命令忽略它。`/skill <name>
<task>` 的 `SkillRunIntent` 由前端通过既有 `/chat/stream`（请求体加 `skill` 字段）履约，
`AgentRuntime.run/runStream(skill_name=...)` 加载显式 skill（§9.3）。

## Web 前端集成（`app/webgui/index.html`）
- 输入首字符为 `/` 时，防抖调用 `GET /commands/complete`，渲染 `CommandPopup`。
- Tab 补全、↑↓ 选择、Esc 关闭；Enter 分发（`/` 开头走 `/commands/dispatch`，否则走 chat）。
- 收到 `CreateSessionIntent`：有 workspace→直接 `POST /sessions`（失败则打开对话框预填）；
  无 workspace→复用 `WorkspaceDialog`（新增 `initialPath`/`initialTitle` prop）。
- `list/switch/rename/delete` Intent 复用前端既有 `loadSessions/switchSession/renameSession/deleteSession`。
- 收到 `SkillRunIntent`：以 `send(task, skill_name)` 复用 `/chat/stream`（请求体带 `skill` 字段，§9.3 显式 skill）。
- 收到 `outcome.kind==="result"`（`/memory`、`/compact`、`/skill list|show|usage`、`/exit`）：渲染为 `cmd` 结果卡片（`msgReducer` 的 `add-cmd`）。
- 创建逻辑统一为 `createSession(workspace,title)`（对话框与直接创建共用，无重复实现）。
- 为让 `/session new` 在零会话时可用，composer 文本框改为始终启用；无会话发普通消息
  时提示「先创建会话或用 /session new」。

## 如何新增命令（`/workspace`、`/agent`、`/tool` 等）
1. 在 `app/runtime/commands/` 定义 `SlashCommand`（`name`、`params`、`resolve`）。
2. `resolve` 返回 `CommandOutcome`：UI 交互型→`kind="intent"` + 新 Intent 子类；结果型→
   `kind="result"`。
3. 在 bridge（`app/runtime/__init__.py`）注册。
4. 前端为新 Intent 实现履约逻辑（调用已有 REST 或自有 UI）。
5. 若命令需要本地 FS（如路径补全），复用 `PathCompleter`（`DirectoryLister` 注入）。
6. **不要注册只解析不执行的桩命令**——补全会暴露它、分发会失败。

## 重要设计说明（README 对齐）
- **(a) 未来 `/workspace` 必须只读**：workspace 创建后不可变（`Session.workspace_path`
  无 setter；`WorkspaceManager.bindWorkspace` 拒绝重绑；`SessionUpdateRequest extra='forbid'`
  拒绝 PATCH 带 workspace）。`/workspace` 只能「查看当前 workspace」，不能 set/mutate；
  要换 workspace 须新建会话。
- **(b) §8.1「设置 workspace」= 创建时设置**：mandatory + immutable；§8.1 的
  「workspace 未设置」状态在创建时即被杜绝（tools 对未绑定会话报 no-workspace 错误）。
- **(c) §2.5「由 CLI 直接处理」已被 汇总#3「由 runtime 处理」取代**：master 无 CLI，
  勿据旧措辞要求重建 CLI。
- **(d) `/memory`、`/compact`、`/skill list|show|usage` 为 result-返回型**：`resolve` 直接调用
  Runtime 组件（`MemoryStore`/`CompactionManager.compactNow`/`SkillRegistry`/`SkillUsageTracker`）
  执行并返回 `kind="result"`；Gateway `/commands/dispatch` 直接回传结果，**无需新建 router**。
  `/compact`、`/skill usage` 为会话级，dispatcher 从前端传入 `session_id`（`ParsedCommand.session_id`）。
- **(e) `/skill <name> <task>` 复用既有 chat 流**：emit `SkillRunIntent`，前端以 `send(task, skill_name)`
  调 `/chat/stream`（`ChatRequest.skill` -> `AgentRuntime.run/runStream(skill_name=...)`，§9.3 显式
  skill；显式 skill 用法记为 `source="explicit"`）。`/compact` 遵循 §4.7：`compactNow` 只在摘要
  成功后推进 `compacted_up_to`，失败不删旧消息。
- **(f) 不注册解析桩**：未实现的命令保持未注册。
- **`LocalFilesystemAccessor`**：只读、仅返回目录 basename，不暴露文件内容、无写能力
  （§8.6：Gateway 不因命令系统新增改文件/执行命令能力）。

## 统一文件输入（`/file` + 上传，README §6.5）

所有文件来源汇入一种 `Attachment`，Agent 核心只认 `Attachment`，不关心来源、不引入 Web/CLI 平台逻辑：

- **核心协议**（`agent/attachments/`）：`Attachment`（含 `source`/`original_path`）、`AttachmentService`
  （`createAttachment`/`list`/`get`/`loadContent`/`delete`）、`FileReader`（`read`/`detectMime`）。
- **Gateway 实现**：`AttachmentIndex`（实现 `AttachmentService`，封装 `AttachmentStore`）+ `LocalFileReader`。
  bridge 注入给核心消费者（`ContextBuilder`、`/file` 命令）。
- **统一漏斗 `createAttachment`**：web 上传/paste/拖拽（`POST /attachments?source=`）与 `/file <path>`
  （`FileReader.read` -> `createAttachment`）都走同一接口；`source` 标 provenance
  （`web_upload`/`file_command`/`paste`/`drag_drop`），`original_path` 记 `/file` 的本地路径（其余 None）。
- **`/file <path>`**（会话级，result）：`FileReader` 读本地路径 -> `createAttachment(source=file_command, original_path=path)`。
  用户自行上传，**不走 approval、不进 workspace**；路径补全用 `PathCompleter(dirs_only=False)`（补全文件）。
- **持久化**：元数据落盘 `data/sessions/<sid>/attachments/index.json`（启动加载）；字节本就在磁盘。重启不丢、无孤儿。
- **进入 LLM**（§6.5）：`ContextBuilder` 注入 `[Attachments]` 清单（含 source/path）+ 小文本（≤12KB、text/*）内联；
  二进制/大文件走清单 + `copy_attachment_to_workspace` + `read_file`。

## 已实现
- `/session new|list|switch|rename|delete`（Intent，复用 `/sessions` REST）。
- `/memory add|list|delete`、`/compact`、`/skill list|show|usage|<name> <task>`、`/exit`（见上各节）。
- `/file <path>`（result，会话级，`FileReader`+`AttachmentService`；不走 approval/workspace；文件路径补全）。
- 统一文件输入：`Attachment`+`AttachmentService`/`FileReader` 协议；web/paste/drag/`/file` 共用 `createAttachment`；
  元数据 `index.json` 持久化；`ContextBuilder` 注入附件清单+文本内联（修「附件不进 LLM」根因）。
- 框架：注册/搜索/解析/补全（命令名、子命令、flag、`--flag=value`、路径值、位置参数值）/分发（含 `session_id`）。
- 路径补全：`~`/相对/绝对、目录或文件、跨 OS。
- Gateway `/commands/search|complete|dispatch`（`session_id`）+ `/chat`、`/chat/stream`（`skill`）+ `/attachments`（`source`）。

## 暂未实现
- 无。README 要求的 14 条斜杠命令（`/exit`、`/session`×5、`/memory`×3、`/compact`、`/skill`×4）均已实现，
  另加统一文件输入命令 `/file`。`/exit` 在 web 端为 no-op（仅提示）；未来恢复 CLI 时，进程退出应由 CLI 直接处理（不经 Gateway）。
