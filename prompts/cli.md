# Task：实现 Textual CLI（Step0~Step9 全功能）

## 背景

SJTUClaw 的 Step0~Step9 已全部实现，包括：Runtime、Provider、Session、Context Builder、Memory、Summary/Compaction、Tool Registry、Agent Loop、Gateway、Scheduler、Workspace、Approval、Skill System。现在需要在 `app/cli` 下实现完整的 Textual CLI。**本任务仅实现 CLI。**绝对不要修改 Runtime、Provider、Tool 及任何业务逻辑。CLI 只是 Runtime 的可视化层。

---

# 核心原则

整个 CLI 必须遵循以下原则：Runtime 是唯一的数据源（Single Source of Truth）。CLI 不保存业务状态，不拼 Prompt，不管理 Session，不执行 Tool，不调用 Provider。CLI 所有操作全部调用 Runtime 已有接口。Runtime 发生变化时，CLI 仅负责刷新 UI。

---

# 目录

所有代码放到 `app/cli`。建议组织如下：
```
app/cli/
    app.py
    screens/
    widgets/
    views/
    panels/
    events/
    css/
    assets/
    __init__.py
```
允许根据实际情况增加目录。不要修改 Runtime。

---

# UI 布局

整个界面采用固定布局。
```
┌──────────────────────────────────────────────────────────────────────────────────────────────┐
│ SJTUClaw                    Provider / Model                    Current Session              │
├──────────────────────┬───────────────────────────────────────────────────────────────────────┤
│                      │                                                                       │
│ Sessions             │                                                                       │
│ Workspace            │                      Conversation                                     │
│ Skills               │                                                                       │
│ Memory               │                                                                       │
│ Scheduler            │                                                                       │
│                      │                                                                       │
│                      │                                                                       │
├──────────────────────┼───────────────────────────────────────────────────────────────────────┤
│ Status               │ > User Input                                                         │
├──────────────────────┴───────────────────────────────────────────────────────────────────────┤
│ F1 Help   Ctrl+N Session   Ctrl+L Clear   Ctrl+C Quit                                       │
└──────────────────────────────────────────────────────────────────────────────────────────────┘
```
布局固定，不要运行时动态改变布局。

---

# Header

Header 显示 SJTUClaw、当前 Provider、当前 Model、当前 Session Name、Runtime Status。例如：`SJTUClaw      OpenAI:gpt-4.1      Session: default`。Header 必须自动刷新。

---

# Footer

使用 Textual Footer。至少支持：F1 Help、Ctrl+N New Session、Ctrl+L Clear、Ctrl+C Quit。以后允许继续增加。

---

# 左侧 Sidebar

Sidebar 固定宽度，使用 TabbedContent。包含五个 Tab：Sessions、Workspace、Skills、Memory、Scheduler。不要弹窗，全部放 Sidebar。

---

## Sessions

显示已有 Session。支持新建、删除、切换、刷新。使用 ListView。切换 Session 后 Conversation 自动刷新。

---

## Workspace

直接显示 Runtime Workspace。推荐使用 DirectoryTree。支持浏览目录、展开目录、查看文件。不要编辑文件，不要直接修改文件。

---

## Skills

显示所有已安装 Skill，包括名称、描述（如果 Runtime 提供）。支持刷新。不要加载 Skill，不要卸载 Skill，Runtime 已负责。

---

## Memory

显示当前用户 Memory。如果 Runtime 支持，显示 Pin、Summary、User Memory。只负责展示。

---

## Scheduler

显示当前所有 Task，包括 Pending、Running、Finished。只展示 Runtime 数据。

---

# Conversation

Conversation 是整个界面的主体。使用 VerticalScroll，不要直接使用一个 Markdown Widget。Conversation 应支持无限滚动，新消息自动滚动到底部，允许查看历史。

---

# Message Widget

不要把所有消息都渲染成 Markdown。至少区分：UserMessage、AssistantMessage、ToolCallMessage、ToolResultMessage、ApprovalMessage、SystemMessage、ErrorMessage。每一种单独实现 Widget。例如：
```
User
你好
```
```
Assistant
你好，请问需要什么帮助？
```
```
🔧 Tool
read_file("README.md")
```
```
📄 Observation
...
```
```
Approval Required
Write file:
src/main.py
```
不要把 Tool 混在 Assistant 回复里。

---

# Markdown

Assistant Message 支持 Markdown、Code Block、Table、List、Quote。代码块需要保持缩进。支持长文本滚动。

---

# Streaming

Runtime 如果支持 Streaming，CLI 必须支持逐 Token 更新，不要等待全部结束再显示。Streaming 过程中 Status 显示 `Streaming...`。

---

# Input

底部使用 Input Widget。要求：Enter 发送消息，Shift+Enter 换行。发送期间 Input 禁止重复提交，结束后恢复。

---

# Slash Command

CLI 必须支持 Slash Command。当用户输入 `/` 时，立即弹出命令补全菜单（Command Palette）。菜单跟随输入实时过滤。支持 ↑ ↓ 选择、Tab 自动补全、Enter 确认、Esc 关闭。不要阻塞输入框。

---

# Command 列表

至少支持：`/help`、`/session new`、`/session list`、`/session switch`、`/session delete`、`/workspace`、`/memory list`、`/memory add`、`/memory delete`、`/skill list`、`/skill reload`、`/scheduler list`、`/scheduler add`、`/scheduler remove`、`/clear`、`/exit`。如果 Runtime 已提供更多命令，则自动加载。不要在 CLI 中写死命令逻辑。CLI 应尽量从 Runtime 或 Command Registry 获取命令定义。

---

# 自动补全

Command 必须支持自动补全。例如输入 `/se` 显示 `/session new`、`/session list`、`/session switch`、`/session delete`。继续输入 `/session s` 显示 `/session switch`。Tab 自动补全 `/session switch`。

---

# Command Help

选中命令后右侧（或下方）显示帮助信息。例如：
```
/session switch
切换到指定 Session。
Usage: /session switch <session_name>
```
帮助信息应来自 Command 定义，不要写死在 UI 中。

---

# 参数提示

支持参数提示。例如输入 `/session switch` 自动列出 default、test、paper。输入 `/skill` 自动列出 python、latex、paper、report。输入 `/workspace` 自动补全 Workspace 下路径。所有参数补全都应调用 Runtime 已有接口，不要重复扫描文件系统。

---

# 模糊匹配

Command Palette 应支持模糊匹配。例如输入 `/mem` 匹配 `/memory list`、`/memory add`、`/memory delete`。输入 `/sch` 匹配 `/scheduler list`、`/scheduler add`、`/scheduler remove`。

---

# Command History

Slash Command 应支持历史记录。按 ↑ 浏览历史命令，支持再次执行。

---

# Unknown Command

输入 `/abc` 不要崩溃。显示：`Unknown command: /abc`，`输入 /help 查看所有命令。`

---

# Command Architecture

不要在 Input Widget 中使用大量 if/else 判断命令。建议实现：CommandRegistry → CommandDefinition → CompletionEngine → CommandPalette → CommandExecutor。其中 CommandDefinition 至少包含：name、description、usage、aliases、argument schema、completion callback、execute callback（调用 Runtime）。CLI 仅负责展示命令、自动补全、参数提示、调用 Runtime。不要在 CLI 中实现任何业务逻辑。

---

# 验收标准（补充）

完成后确认：输入 "/" 自动弹出命令菜单、支持实时过滤、支持模糊搜索、支持 Tab 自动补全、支持参数自动补全、支持 Workspace 路径补全、支持 Session 名称补全、支持 Skill 名称补全、支持命令历史、支持帮助信息、Unknown Command 不会导致程序崩溃、Command Palette 不影响普通聊天输入。

---

# Status

输入框左侧增加 Status。至少包括：Idle、Thinking、Calling Tool、Waiting Approval、Streaming、Finished、Error。状态完全来自 Runtime，不要自行维护状态。

---

# Approval

Runtime 发出 Approval 请求时，Conversation 插入一个 Approval Message。允许 Approve、Reject。Approval 完成后立即恢复 Agent，不要阻塞整个 UI。

---

# Tool

Tool 开始时 Conversation 插入 Tool Started，Tool 完成时插入 Tool Result。不要隐藏 Tool，所有 Tool 都必须可见，方便 Debug。

---

# Runtime Event

如果 Runtime 已实现事件机制，CLI 必须监听。例如：AssistantDelta、ToolStart、ToolEnd、Approval、SessionChanged、MemoryUpdated、SchedulerUpdated、WorkspaceUpdated。UI 根据事件刷新，不要主动轮询。如果 Runtime 暂无事件接口，则使用已有公开 API 实现最小侵入式刷新，不要修改 Runtime。

---

# 快捷键

至少支持：Ctrl+N 新建 Session、Ctrl+L 清空 Conversation、Ctrl+R 重新生成最后一次回复（如果 Runtime 已支持）、Ctrl+C 退出、F1 帮助。快捷键必须集中管理，不要散落各处。

---

# CSS

所有样式放 `app/cli/css/`，不要在 Python 中硬编码颜色。支持深色主题、Textual 默认主题。不要依赖终端颜色。

---

# 日志

CLI 自身可以输出调试日志。但不要打印 Runtime 内部对象，不要打印 API Key，不要打印完整 Prompt。

---

# 异常处理

任何 Runtime 异常都不能导致 CLI 崩溃。Conversation 插入 Error 及错误信息，程序继续运行。

---

# 性能要求

Conversation 支持至少 1000 条消息。Sidebar 切换流畅。Streaming 不卡顿。不要频繁重建整个界面，尽量只更新发生变化的 Widget。

---

# 禁止事项

禁止修改 Runtime、Provider、Tool Registry、Session、Context Builder、Memory、Workspace、Approval、Scheduler、Skill、Gateway。禁止新增任何业务逻辑。禁止重复实现 Runtime 功能。禁止直接调用 OpenAI。禁止直接调用 Anthropic。禁止重新拼 Prompt。CLI 必须完全复用已有 Runtime。

---

# 验收标准

完成后请逐项验证：能正常启动 Textual CLI、Header 正确显示 Runtime 信息、Footer 快捷键正常、Sidebar 五个 Tab 全部可用、Session 可切换且 Conversation 同步刷新、Workspace 正确显示目录树、Skills 正确显示已加载 Skill、Memory 正确显示 Runtime Memory、Scheduler 正确显示任务、Conversation 正确显示所有历史消息、User/Assistant/Tool/Approval/Error 使用不同 Widget、Assistant 支持 Markdown 与代码块、Streaming 正常逐 Token 更新、Tool 调用过程完整可见、Approval 可交互、Runtime 状态正确显示、快捷键全部正常、Runtime 异常不会导致 CLI 崩溃、整个实现未修改 Runtime 任意代码。全部通过后结束任务。