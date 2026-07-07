# Task：实现 SJTUClaw Textual CLI（完整 TUI）

## 项目背景

SJTUClaw Step0~Step9 已全部完成。目前 Runtime 已实现：Provider、Session、Context Builder、Memory、Summary/Compaction、Tool Registry、Agent Loop、Workspace、Approval、Scheduler、Skill System。现在需要实现一个完整的 Textual CLI。整个 CLI 必须只是 Runtime 的展示层（Presentation Layer），绝不能包含业务逻辑。CLI 的职责只有：展示 Runtime 状态、接收用户输入、调用 Runtime API、接收 Runtime Event、更新界面。CLI 不允许管理 Session、拼接 Prompt、调用 LLM、执行 Tool、保存 Memory、保存 Workspace、实现任何 Agent Logic。所有业务逻辑必须复用 Runtime。

---

# 总体设计原则

整个 CLI 采用 **Runtime First** 架构。
```
                   User
                     │
               Textual CLI
                     │
        Runtime Public API/Event
                     │
                Agent Runtime
                     │
       Session / Tool / Memory ...
```
Runtime 是唯一的数据源（Single Source of Truth）。所有 Widget 都只能通过 Runtime 提供的数据刷新，不要维护第二份状态。

---

# 整体界面

```
┌──────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ SJTUClaw                  Provider:gpt-4.1                  Session:default                Status:Streaming │
├──────────────────────┬───────────────────────────────────────────────────────────────────────────────────────┤
│                      │                                                                                       │
│ Sessions             │                                                                                       │
│ Workspace            │                           Conversation                                                │
│ Skills               │                                                                                       │
│ Memory               │                                                                                       │
│ Scheduler            │                                                                                       │
│ Logs                 │                                                                                       │
│                      │                                                                                       │
│                      │                                                                                       │
├──────────────────────┼───────────────────────────────────────────────────────────────────────────────────────┤
│ Status               │ > 帮我总结 README                                                                    │
├──────────────────────┴───────────────────────────────────────────────────────────────────────────────────────┤
│ F1 Help   Ctrl+N Session   Ctrl+P Command   Ctrl+L Clear   Ctrl+C Quit                                      │
└──────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

布局固定，运行期间不要改变布局。

---

# 页面组成

整个页面由六部分组成：Header、Sidebar、Conversation、Status、Input、Footer。

---

# Header

Header 永远位于顶部。显示：SJTUClaw、Provider、Model、Current Session、Runtime Status。例如：`SJTUClaw  OpenAI:gpt-4.1  Session:default  Streaming`。Header 数据全部来自 Runtime，不允许维护缓存，Runtime 状态改变立即刷新。

---

# Sidebar

左侧 Sidebar 固定宽度，建议 28~35 Columns。使用 TabbedContent。包含：Sessions、Workspace、Skills、Memory、Scheduler、Logs。Sidebar 只负责展示。

---

## Sessions

显示所有 Session。数据来自 Runtime → SessionManager → Session List。支持新建、删除、重命名、切换、刷新。点击 Session 触发 Runtime.switch_session() → Conversation Reload。CLI 不保存聊天记录，Conversation 永远重新读取 Runtime。

---

## Workspace

显示 Workspace。推荐 DirectoryTree。目录来自 Runtime → Workspace Manager → Workspace Root。支持展开目录、折叠目录、查看文件、刷新目录。不要编辑文件、删除文件、直接修改文件，所有修改必须通过 Runtime。

---

## Skills

显示 Installed Skills、Loaded Skills、Skill Description。数据来自 Runtime → Skill Registry。支持刷新。不要负责 Load、Unload、Install。

---

## Memory

显示 Pinned Memory、User Memory、Summary。数据来自 Runtime → Memory Store。CLI 不修改 Memory。

---

## Scheduler

显示 Pending、Running、Finished、Failed。数据来自 Runtime → Scheduler。支持刷新。不要直接创建 Job。

---

## Logs

显示 Runtime Event。例如：Tool Start、Tool End、Approval、Error、Scheduler Trigger、Memory Update。Logs 仅用于 Debug。

---

# Conversation

Conversation 是整个页面主体。使用 VerticalScroll。Conversation 不保存消息，每条消息都是一个 Widget。不要整个窗口只有 Markdown。必须支持：UserMessage、AssistantMessage、ToolCallMessage、ToolResultMessage、ApprovalMessage、ErrorMessage、SystemMessage。不同 Widget 使用不同样式。

---

## UserMessage

显示 User 及内容。

---

## AssistantMessage

支持 Markdown、Code Block、Table、List、Quote、Streaming。

---

## ToolCallMessage

例如：`🔧 Tool  read_file("README.md")`。Tool 独立显示，不要混入 Assistant。

---

## ToolResultMessage

例如：`📄 Observation  ......`。支持折叠，默认展开。

---

## ApprovalMessage

例如：`Approval Required  Write: src/main.py`。按钮 Approve、Reject。点击按钮触发 Runtime.approve() 或 Runtime.reject()，不要自己修改状态。

---

## ErrorMessage

Runtime 抛出异常时 Conversation 插入 Error 及内容，程序继续运行。

---

# Streaming

Runtime 如果支持 Streaming，Conversation 必须支持逐 Token 更新，不要等待全部完成。Streaming 结束自动切换 Finished。

---

# Status

位于输入框左侧。显示：Idle、Thinking、Calling Tool、Waiting Approval、Streaming、Finished、Error。数据来自 Runtime Event，不要自己维护状态。

---

# Input

底部 Input Widget。支持 Enter 发送消息，Shift+Enter 换行。发送期间 Input Disable，结束恢复。

---

# Slash Command

输入 `/` 立即弹出 Command Palette。支持实时过滤、Tab 自动补全、Esc 关闭、↑↓ 选择、Enter 执行。

---

## Command

至少支持：`/help`、`/session new`、`/session switch`、`/session delete`、`/session list`、`/workspace`、`/memory list`、`/memory add`、`/memory delete`、`/skill list`、`/scheduler list`、`/scheduler add`、`/scheduler remove`、`/clear`、`/exit`。CLI 不实现命令，Command 全部调用 Runtime。

---

## 参数补全

例如 `/session switch` 自动列出 default、test、demo。`/skill` 列出 python、paper、latex。`/workspace` 补全路径。补全数据全部来自 Runtime。

---

# 快捷键

支持：Ctrl+N 新建 Session、Ctrl+P 打开 Command Palette、Ctrl+L 清空 Conversation、Ctrl+R 重新生成、Ctrl+C 退出、F1 帮助。统一管理。

---

# Runtime 与 UI 关系

所有 Widget 都绑定 Runtime。例如：Session Widget → Runtime.list_sessions()，Workspace Widget → Runtime.workspace()，Memory Widget → Runtime.memory()，Scheduler Widget → Runtime.scheduler()，Conversation → Runtime.messages()。不要复制数据。

---

# Runtime Event

CLI 必须监听 Runtime Event。例如：UserMessage、AssistantDelta、AssistantFinished、ToolStart、ToolResult、ApprovalRequested、ApprovalFinished、MemoryUpdated、WorkspaceUpdated、SchedulerUpdated、SessionChanged、RuntimeStatusChanged、Error。UI 收到事件更新对应 Widget，不要刷新整个页面。

---

# 推荐架构

```
TextualApp
├── Header
├── Sidebar
│      ├── Sessions
│      ├── Workspace
│      ├── Skills
│      ├── Memory
│      ├── Scheduler
│      └── Logs
├── Conversation
│      ├── UserMessage
│      ├── AssistantMessage
│      ├── ToolCall
│      ├── ToolResult
│      ├── Approval
│      └── Error
├── StatusBar
├── Input
└── Footer
```
所有组件均通过 Runtime API 和 Runtime Event 通信。组件之间禁止直接通信。例如 Conversation 不允许直接访问 Session Widget，Memory Widget 不允许直接刷新 Workspace。所有刷新必须经过 Runtime。

---

# 推荐代码结构

```
app/cli/
    app.py
    css/
    widgets/
        conversation.py
        sidebar.py
        status.py
        input.py
        header.py
        footer.py
    messages/
        assistant.py
        user.py
        tool.py
        approval.py
        error.py
    panels/
        sessions.py
        workspace.py
        skills.py
        memory.py
        scheduler.py
        logs.py
    commands/
        registry.py
        palette.py
        completion.py
    events/
        dispatcher.py
```
所有 UI 代码集中在 app/cli，不要修改 Runtime。

---

# 验收标准

完成后验证：CLI 能正常启动、Header 自动显示 Runtime 信息、Footer 快捷键正常、Sidebar 六个 Panel 全部正常显示、Session 切换立即刷新 Conversation、Workspace 正确显示目录树、Skills 正确显示所有 Skill、Memory 正确显示 Runtime Memory、Scheduler 正确显示任务、Logs 正确显示 Runtime Event、Conversation 正确显示全部 Message 类型、Assistant 支持 Markdown/代码块/表格、Streaming 正常逐 Token 更新、Tool 调用全过程可见、Approval 可交互、Runtime 状态实时刷新、Slash Command 正常工作、Command Palette 支持自动补全、Session/Skill/Workspace 参数支持补全、Unknown Command 不会导致程序崩溃、Runtime 异常不会导致 CLI 崩溃、整个 CLI 未修改 Runtime 的任何业务逻辑、所有数据均来自 Runtime 不存在重复状态。