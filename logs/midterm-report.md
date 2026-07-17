# SJTUClaw 中期报告

## 项目概述

SJTUClaw 是一个通用 Agent 框架。核心层使用 Python 实现，Web 后端使用 FastAPI，前端采用 React，命令行界面使用 Textual，定时任务由 APScheduler 实现，数据通过本地 JSON 持久化。

## 总体架构
### 前端层
- **Textual TUI**：命令行终端界面
- **WebGUI**：React 网页应用
- **Scheduler**：基于 APScheduler 的任务调度器

### Gateway 层
- **Chat**：对话
- **Session**：会话管理
- **Attachment**：附件
- **Approval**：审批
- **Command**：命令
- **Task**：任务
- **Download**：下载
- **Config**：配置

### 核心层
- **AgentRuntime**：核心运行时，负责 LLM Loop、Tool Loop、Approval 和 Abort 控制
- **ContextBuilder**：上下文构建器
- **CompactionManager**：上下文压缩管理器
- **ToolRegistry / ToolExecutor**：工具注册与执行
- **ApprovalManager**：审批管理器
- **SkillRegistry**：技能注册器

## 已实现的功能

### Step 0–2：LLM、对话与 Session
- 实现统一接口支持 Anthropic 和 OpenAI 格式，对配置和网络错误提供明确异常。
- `AgentRuntime` 支持流式与非流式对话。
- `Conversation` 保存多轮消息。
- 每个 Session 有独立的标题、消息、总结和 Workspace。
- 通过 `SessionStore` 持久化，支持创建、切换、重命名、删除及重启恢复。

### Step 3–4：上下文管理
- `ContextBuilder` 按 System Prompt、Soul、Skill、Memory、Summary 和近期消息构建上下文，稳定上下文不会被普通对话覆盖。
- `CompactionManager` 在 Token 超过阈值时压缩旧消息，也支持手动触发；失败时不推进索引、不删除原消息。

### Step 5：Tool Loop
- 提供统一的 Tool 注册、校验和执行接口。
- 实现时间查询、目录与文件操作、Shell、附件读取和下载的工具。
- 模型返回 Tool Call 后，核心层执行工具、写入 Tool Result，并继续调用模型直到获得最终回复。

### Step 6：Gateway 与 UI
- Gateway 提供 Session 管理、附件、审批、命令等功能。
- WebGUI 支持 Session 管理、附件上传、审批和任务面板等功能。
- TUI 支持 Slash Command、补全、流式回复和审批交互。

### Step 7：Scheduler
- 支持一次性和 Cron 任务，可恢复任务并记录状态与历史。
- 任务触发后调用统一的 `AgentRuntime.run()`。
- 单次失败不影响后续周期，重叠执行会被跳过。

### Step 8：Workspace 与 Approval
- Session 创建时绑定不可修改的 Workspace。
- 自动检测并禁止访问和修改 Workspace 以外的文件。
- Approval 提供 `ask`、`accept_edits`、`plan` 和 `full` 四种模式。
- 写入及 Shell 操作均需通过权限判断。

### Step 9：Skill 系统
- Skill 使用 `skills/<name>/SKILL.md` 定义。
- Registry 启动时只加载索引，使用时按需读取完整内容。
- 用户可通过 `/skill` 显式调用，模型也可自主选择；自主调用需要审批。

## 待实现功能
- 进一步完善 UI,接入多模态模型
- 实现更加完善的 Skill 系统
- 接入飞书、Canvas 等学习工作平台，成为生活小帮手