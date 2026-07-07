# SJTUClaw 开发进度

## Bootstrap (Task 0) —— 项目初始化

**完成时间**: 2026-07-06

### 所做工作

- 初始化 Git 仓库（`git init`）
- 创建 `.gitignore`，忽略 `__pycache__/`、`*.pyc`、IDE 配置、`node_modules/`、`dist/`、`build/`、`*.db`、`data/`、`logs/`，以及 `config/*` 但保留 `.gitkeep` 和 `*.example.json`
- 创建 `requirements.txt`，包含所有基础依赖：pydantic, pydantic-settings, httpx, openai, anthropic, textual, rich, fastapi, uvicorn, SQLAlchemy, loguru, APScheduler, PyQt6
- 执行 `pip install -r requirements.txt`，所有依赖安装成功
- 创建 `config/.gitkeep`（确保 config 目录被 Git 跟踪）
- 创建 `config/models.example.json` 作为配置模板，所有 api_key 均为空字符串
- 创建完整工程目录结构：agent/（含 runtime, providers, context, sessions, memory, tools, scheduler, workspace, approval, skills）、gateway/、cli/、app/webgui/（含 DesktopApp.py + React 前端）、tests/、scripts/、data/（含 attachments, downloads, workspace）、logs/、docs/
- 所有 Python 包目录均创建空的 `__init__.py`

### 新增文件

- `.gitignore`
- `requirements.txt`
- `config/.gitkeep`
- `config/models.example.json`
- `agent/__init__.py`
- `agent/runtime/__init__.py`
- `agent/providers/__init__.py`
- `agent/context/__init__.py`
- `agent/sessions/__init__.py`
- `agent/memory/__init__.py`
- `agent/tools/__init__.py`
- `agent/scheduler/__init__.py`
- `agent/workspace/__init__.py`
- `agent/approval/__init__.py`
- `agent/skills/__init__.py`
- `gateway/__init__.py`
- `cli/__init__.py`
- `app/webgui/__init__.py`
- `tests/__init__.py`
- `scripts/__init__.py`

### 注意事项

- 未修改 README.md
- 未实现任何 Runtime 或业务逻辑
- 未写入任何真实 API Key
- config/ 下所有具体配置文件（models.json, system_prompt.md, soul.md）由 .gitignore 忽略，需用户自行创建

## Step 0 —— LLM API 接入

**完成时间**: 2026-07-06

### 所做工作

- 创建 `agent/providers/ModelConfig.py`：使用 Pydantic 定义 `ModelConfig`，包含 `type`（openai/anthropic）、`base_url`、`api_key`、`model` 字段，字段缺失通过 Pydantic 验证
- 创建 `agent/providers/ModelLoader.py`：实现 `loadModel()` 函数，读取 `config/models.json`，返回 `ModelConfig`。检查文件存在性、JSON 格式、default 键、模型键、必填字段完整性。全部缺失抛出 `ModelLoadError`
- 创建 `agent/providers/LLMClient.py`：实现 `LLMClient`，根据 `ModelConfig.type` 初始化 OpenAI 或 Anthropic 客户端，提供统一 `chat(messages) -> str` 接口。错误处理覆盖 API 失败、HTTP 失败、空响应等情况，抛出 `LLMError`
- 创建 `Main.py`：程序入口，读取配置 → 初始化 Client → 构造 messages → 调用 LLM → 输出 `Assistant:` 回复。所有错误打印到 stderr 并以非 0 退出码退出。messages 固定为 `"你好，请介绍一下自己。"`

### 新增文件

- `agent/providers/ModelConfig.py`
- `agent/providers/ModelLoader.py`
- `agent/providers/LLMClient.py`
- `Main.py`

### 验证结果

- `ModelConfig` 正常构造，非法 type 被拒绝
- `ModelLoader` 文件缺失、default 缺失、模型缺失、字段缺失均抛出明确异常
- `LLMClient` 可正常初始化（实际 API 调用需用户填入 API Key）
- `Main.py` 在无网络时输出 `LLM request failed: Connection error.`

### 注意事项

- 未实现：多轮对话、Session、Memory、Tool、Gateway、Scheduler 等后续 Step 功能
- 各模块严格单一职责：model_config 不知道文件格式，model_loader 不知道 LLM，llm_client 不知道配置位置
- 无循环依赖：provider 不引用 main

## Step 1 —— CLI 多轮对话

**完成时间**: 2026-07-06

### 所做工作

- 创建 `agent/runtime/Conversation.py`：实现 `Conversation`，维护内存中的 messages 列表，提供 `appendUser()`、`appendAssistant()`、`messages()`、`clear()` 接口
- 创建 `agent/runtime/ChatService.py`：实现 `ChatService`，协调 Conversation 与 LLMClient，提供 `send(user_text) -> assistant_text`，LLM 失败时用户消息保留、不追加空 assistant
- 修改 `Main.py`：从单次调用改为 CLI 循环，支持 `/exit` 退出，User>/Assistant> 格式输出

### 新增文件

- `agent/runtime/Conversation.py`
- `agent/runtime/ChatService.py`

### 验证结果

- Conversation 正确维护 user/assistant 交替顺序
- ChatService 发送完整历史给 LLM，非仅最后一条
- ChatService 在 LLM 失败时不追加空 assistant，用户消息保留，下一轮可继续
- `/exit` 正常退出并输出 `bye.`，退出码 0

### 注意事项

- 未修改 Step0 的 ModelConfig、ModelLoader、LLMClient 接口
- Conversation 仅存在内存，程序退出后历史丢失
- 未实现 Session、Memory、Tool 等后续功能
- 依赖关系：main → ChatService → Conversation → LLMClient，无反向依赖

## Step 2 —— 多 Session 与持久化

**完成时间**: 2026-07-06

### 所做工作

- 创建 `agent/sessions/Session.py`：定义 `Session`，包含 `session_id`、`title`、`conversation`、`created_at`、`updated_at`
- 创建 `agent/sessions/SessionStore.py`：实现 `SessionStore`，负责 JSON 持久化，一份 Session 一个文件存储在 `data/sessions/`
- 创建 `agent/sessions/SessionManager.py`：实现 `SessionManager`，负责 session 创建、切换、重命名、删除，内部维护当前 session，启动时自动加载磁盘 session
- 修改 `agent/runtime/ChatService.py`：从直接使用 `Conversation` 改为通过 `SessionManager` 获取当前 session 的 conversation
- 修改 `Main.py`：新增 `/session new`、`/session list`、`/session switch <id>`、`/session rename <id> <title>`、`/session delete <id>` 命令，退出时自动保存所有 session，启动时自动恢复

### 新增文件

- `agent/sessions/Session.py`
- `agent/sessions/SessionStore.py`
- `agent/sessions/SessionManager.py`

### 验证结果

- Session 创建、字段完整
- Session JSON 持久化、重启恢复正常
- 多 Session 历史隔离
- Session 命令全部 CLI 处理，不调用 LLM
- JSON 损坏时提示 `Invalid session file.`，不影响其它 session
- 切换 session 后历史隔离正确

### 注意事项

- 未修改 Conversation、LLMClient 接口
- 未实现 Context Builder、Memory、Soul 等后续功能
- Session 不负责 JSON 读写，Store 不负责切换，Manager 不负责 LLM
- 程序退出时调用 `session_manager.saveAll()` 确保所有 session 持久化

## Step 3 —— System Prompt、Soul 与 Memory

**完成时间**: 2026-07-06

### 所做工作

- 创建 `agent/memory/Memory.py`：定义 `Memory`，包含 `memory_id`、`content`、`created_at`，跨 Session 共享
- 创建 `agent/memory/MemoryStore.py`：实现 `MemoryStore`，提供 `add()`、`delete()`、`list()`、`load()`、`save()`，JSON 持久化到 `data/memory/`
- 创建 `config/system_prompt.md`：系统提示词配置文件
- 创建 `config/soul.md`：Agent 人格定义配置文件
- 创建 `agent/context/ContextBuilder.py`：实现 `ContextBuilder`，提供 `build(session) -> messages`，输出顺序为 System Prompt → Soul → Memory → Conversation
- 修改 `agent/runtime/ChatService.py`：通过 `ContextBuilder` 构建上下文，不再直接拼接 messages
- 修改 `Main.py`：新增 `/memory add <content>`、`/memory list`、`/memory delete <id>` 命令，启动时检查 system_prompt.md 和 soul.md 存在性

### 新增文件

- `agent/memory/Memory.py`
- `agent/memory/MemoryStore.py`
- `agent/context/ContextBuilder.py`
- `config/system_prompt.md`
- `config/soul.md`

### 验证结果

- Memory 创建、持久化、跨 Session 共享正确
- ContextBuilder 构建顺序：System → Soul → Memory → Conversation
- system_prompt.md 缺失 → 抛出 `system_prompt.md not found`
- soul.md 缺失 → 抛出 `soul.md not found`
- ChatService 调用 ContextBuilder.build() 而非自己拼接 messages
- `/memory` 命令由 CLI 处理，不调用 LLM

### 注意事项

- 未修改 Conversation、Session、SessionStore、SessionManager、LLMClient
- Memory 跨 Session 共享，不属于某个 Session
- 未实现 Summary、Compaction、Tool 等后续功能
- 依赖关系：main → ChatService → ContextBuilder → SessionManager → MemoryStore → Session → Conversation → LLMClient

## Step 4 —— Token-based Context Compaction

**完成时间**: 2026-07-06

### 所做工作

- 创建 `agent/context/Summary.py`：定义 `Summary`，包含 `content`、`updated_at`，属于 Session 不属于 Conversation
- 创建 `agent/context/RuntimeConfig.py`：读取 `config/runtime.json`，提供 `context_compaction_threshold` 和 `keep_recent_turns`，缺失抛出异常
- 创建 `agent/context/TokenEstimator.py`：实现 `TokenEstimator`，通过字符数近似估算 token，不调用 LLM
- 创建 `agent/context/Summarizer.py`：实现 `Summarizer`，调用 LLM 生成/更新摘要，忽略 tool 内容
- 创建 `agent/context/CompactionManager.py`：实现 `CompactionManager`，负责 token 估算、增量压缩、更新 Summary、迭代直到低于阈值。Conversation 不删除任何消息
- 创建 `config/runtime.json`：包含 `context_compaction_threshold: 4000` 和 `keep_recent_turns: 8`
- 修改 `agent/sessions/Session.py`：新增 `summary` 属性和 `compacted_up_to` 属性
- 修改 `agent/sessions/SessionStore.py`：增加 Summary 的序列化/反序列化
- 修改 `agent/context/ContextBuilder.py`：输出顺序改为 System → Soul → Memory → Summary → Recent Turns（最近 N 个完整 Turn）
- 修改 `agent/runtime/ChatService.py`：发送请求前调用 CompactionManager.compactIfNeeded()
- 修改 `Main.py`：接入 RuntimeConfig、TokenEstimator、Summarizer、CompactionManager

### 新增/修改文件

- `agent/context/Summary.py`（新增）
- `agent/context/RuntimeConfig.py`（新增）
- `agent/context/TokenEstimator.py`（新增）
- `agent/context/Summarizer.py`（新增）
- `agent/context/CompactionManager.py`（新增）
- `config/runtime.json`（新增）
- `agent/sessions/Session.py`（修改）
- `agent/sessions/SessionStore.py`（修改）
- `agent/context/ContextBuilder.py`（修改）
- `agent/runtime/ChatService.py`（修改）
- `Main.py`（修改）

### 验证结果

- Summary 创建、更新正常，is_empty 正确
- RuntimeConfig 加载成功，文件缺失和字段缺失均抛出明确异常
- TokenEstimator 对不同长度消息返回递增的估计值
- CompactionManager 在超限时自动压缩，生成 Summary，限制 Recent Turns
- LLM Summary 失败时 Conversation 保持完整，Summary 保持旧值
- Summary 持久化到 JSON，重启恢复正常
- 真实 API 调用正常

### 注意事项

- Conversation 永远保存完整历史，不做物理删除
- Summary 属于 Session，不属于 Conversation
- Recent Turns 保持完整 Turn（User + Assistant 成对）
- 未实现 Tool Calling、Gateway、Scheduler 等后续功能

## Step 5 —— Provider-Agnostic Tool Calling Runtime

**完成时间**: 2026-07-06

### 所做工作

- 创建 `agent/runtime/Messages.py`：实现统一消息协议，包含 `BaseMessage`、`UserMessage`、`AssistantMessage`、`SystemMessage`、`ToolCallMessage`、`ToolResultMessage`，支持序列化/反序列化
- 创建 `agent/tools/ToolDefinition.py`、`ToolCall.py`、`ToolResult.py`：Provider 无关的 Tool Protocol
- 创建 `agent/tools/Tool.py`：抽象 Tool 基类（`definition` + `execute()`）
- 创建 `agent/tools/ToolRegistry.py`：Tool Registry，提供 `register()`、`unregister()`、`get()`、`definitions()`
- 创建 `agent/tools/ToolExecutor.py`：Tool Executor，处理 Tool 不存在/崩溃为 error result
- 创建 `agent/providers/ProviderAdapter.py`、`OpenAIAdapter.py`、`AnthropicAdapter.py`：Provider Adapter 层，统一接口 `buildRequest()` + `parseResponse()`
- 创建 `agent/runtime/ChatResponse.py`：`ChatResponse` 数据结构（assistant_message + tool_calls + stop_reason）
- 创建 `agent/runtime/AgentRuntime.py`：`AgentRuntime`，唯一入口 `run(session_id, user_message) → str`，含 Agent Loop
- 升级 `agent/runtime/Conversation.py`：内部存储从 dict 升级为 Protocol Message，新增 `addMessage()` / `getMessages()`，保留 `appendUser()`/`appendAssistant()` 兼容
- 升级 `agent/providers/LLMClient.py`：新增 `chat(messages, tool_definitions) → ChatResponse`，保留 `chatDict()` 兼容
- 升级 `agent/runtime/ChatService.py`：委托 AgentRuntime 处理所有聊天
- 升级 `agent/context/ContextBuilder.py`：build() 返回 `list[BaseMessage]`
- 升级 `agent/context/Summarizer.py`：过滤 ToolCallMessage/ToolResultMessage
- 升级 `agent/context/CompactionManager.py`：支持 BaseMessage 列表
- 升级 `agent/context/TokenEstimator.py`：支持 BaseMessage 列表
- 升级 `agent/sessions/SessionStore.py`：序列化为 Protocol Message 格式
- 升级 `agent/context/RuntimeConfig.py`：新增 `max_tool_iterations`
- 升级 `config/runtime.json`：新增 `max_tool_iterations: 10`
- 升级 `Main.py`：注册 EchoTool，接入 AgentRuntime，新增 `/tools` 命令

### 新增文件（15 个）

- `agent/runtime/Messages.py`
- `agent/runtime/AgentRuntime.py`
- `agent/runtime/ChatResponse.py`
- `agent/tools/Tool.py`
- `agent/tools/ToolDefinition.py`
- `agent/tools/ToolCall.py`
- `agent/tools/ToolResult.py`
- `agent/tools/ToolRegistry.py`
- `agent/tools/ToolExecutor.py`
- `agent/providers/ProviderAdapter.py`
- `agent/providers/OpenAIAdapter.py`
- `agent/providers/AnthropicAdapter.py`

### 验证结果

- Runtime Message Protocol 全类型正常，序列化/反序列化正确
- Tool Registry 注册/卸载/查询正常，definitions() 返回 ToolDefinition
- ToolExecutor 正确执行、Tool 不存在返回 error、Tool 崩溃返回 error
- OpenAIAdapter 和 AnthropicAdapter 正确转换 messages 和 tools
- Real API 测试通过：DeepSeek + AnthropicAdapter 正常对话
- Real Tool 调用通过：AgentRuntime → echo tool → tool result → final assistant 完整链路
- `/tools` CLI 命令列出已注册工具

### 注意事项

- Runtime 不依赖 OpenAI/Anthropic SDK，全部通过 Adapter 转换
- Conversation 永远保存 Protocol Messages，不保存 Provider Messages
- Summary 不包含 ToolCallMessage/ToolResultMessage
- Agent Loop 最大迭代次数来自 `runtime.json` 的 `max_tool_iterations`
- 未实现 Gateway、Scheduler、Workspace、Approval、Skill

## Step 6 —— Gateway & External Entry

**完成时间**: 2026-07-06

### 所做工作

- 创建 `gateway/GatewaySchemas.py`：Pydantic 请求/响应模型，包括 `ChatRequest`, `ChatResponse`, `SessionCreateRequest`, `SessionUpdateRequest`, `SessionResponse`, `AttachmentResponse`, `ErrorResponse`
- 创建 `gateway/GatewayServer.py`：FastAPI Gateway，`GET /health`, `POST /chat`, session CRUD, attachment upload/list
- 创建 `gateway/SessionRouter.py`：Session REST API（`GET /sessions`, `POST /sessions`, `GET/PATCH/DELETE /sessions/{id}`）
- 创建 `gateway/AttachmentStore.py`：`AttachmentStore`（文件存储）和 `AttachmentIndex`（元数据管理），附件按 session 隔离存储
- 创建 `gateway/AttachmentRouter.py`：Attachment REST API（`POST/GET/DELETE /attachments`）
- 创建 `app/webgui/index.html`：React SPA（Chat UI + Session 管理 + 附件上传），使用 React 18 CDN + Babel standalone
- 创建 `app/webgui/DesktopApp.py`：PyQt6 桌面应用，后台运行 Gateway，嵌入 QWebEngineView 加载 React 前端
- 安装 `PyQt6-WebEngine` 依赖

### 新增文件

- `gateway/__init__.py`（已有）
- `gateway/GatewaySchemas.py`
- `gateway/GatewayServer.py`
- `gateway/SessionRouter.py`
- `gateway/AttachmentStore.py`
- `gateway/AttachmentRouter.py`
- `app/webgui/index.html`
- `app/webgui/DesktopApp.py`

### 验证结果

- `GET /health` → 200 `{"status": "ok"}`
- `POST /sessions` → 200 创建 session，返回 metadata
- `POST /chat` → 200 正确调用 AgentRuntime
- 非法请求 → 422
- Session 不存在 → 404
- Attachment 上传/列表/删除 API 正常
- GUI 架构：PyQt6 + QWebEngineView + React 完整集成
- Gateway 不直接调用 LLM/Context/Tool，全部通过 AgentRuntime
- Gateway 长期运行，单次 LLM 失败不退出

### 注意事项

- 所有入口（CLI, GUI, Gateway）复用同一套 AgentRuntime
- GUI 通过 HTTP 与 Gateway 通信，不直接调用 Runtime
- Attachment 绑定 Session，不能跨 Session 访问
- 未实现 Scheduler、Workspace、Approval、Skill

## Step 7 —— Cross-Platform Scheduler

**完成时间**: 2026-07-06

### 所做工作

- 创建 `agent/scheduler/Scheduler.py`：抽象 `Scheduler` 接口（`start()`, `stop()`, `createTask()`, `updateTask()`, `deleteTask()`, `enableTask()`, `disableTask()`, `triggerTask()`, `listTasks()`）
- 创建 `agent/scheduler/SchedulerTask.py`：`SchedulerTask` 数据结构，平台无关（task_id, session_id, name, prompt, cron_expression, enabled, created_at, updated_at），支持序列化/反序列化
- 创建 `agent/scheduler/SchedulerStore.py`：Task 持久化到 `data/tasks/`，程序重启恢复
- 创建 `agent/scheduler/CronScheduler.py`：基于 APScheduler 的 Unix Cron 实现，封装所有平台细节
- 创建 `agent/scheduler/SchedulerManager.py`：`SchedulerManager`，唯一入口，负责创建/更新/删除/启用/禁用/触发任务，触发时调用 AgentRuntime.run()
- 修改 `Main.py`：新增 `/schedule create/update/delete/enable/disable/list/trigger` 命令

### 新增文件

- `agent/scheduler/Scheduler.py`
- `agent/scheduler/SchedulerTask.py`
- `agent/scheduler/SchedulerStore.py`
- `agent/scheduler/CronScheduler.py`
- `agent/scheduler/SchedulerManager.py`

### 验证结果

- SchedulerTask 创建、序列化正确
- CronScheduler 创建/停止正常，非法 cron 表达式被拒绝
- SchedulerStore 持久化/恢复正确
- `/schedule create` → 创建任务，`/schedule list` → 列出任务
- Scheduler 触发时调用 AgentRuntime.run()（含 Context/Memory/Tool 完整链路）
- Task 绑定 Session，触发时恢复对应 Session

### 注意事项

- 所有业务逻辑依赖 Scheduler 抽象接口，不直接调用 crontab
- Task 平台无关，不保存 cron 文件路径
- 未实现 Windows Task Scheduler、macOS Launchd
- 未实现 Workspace、Approval、Skill

## Step 8 —— Workspace、Advanced Tools 与 Approval

**完成时间**: 2026-07-06

### 所做工作

- 创建 `agent/workspace/Workspace.py`：`Workspace` 数据结构（workspace_id, root_path, created_at），每 Session 绑定一个
- 创建 `agent/workspace/PathResolver.py`：`PathResolver`，解析相对路径、阻止 `..`/绝对路径/软链接逃逸
- 创建 `agent/workspace/WorkspaceManager.py`：`WorkspaceManager`，set/get/delete Workspace + 创建 PathResolver
- 创建 `agent/approval/ApprovalRequest.py`：`ApprovalRequest`（approval_id, session_id, tool_call_id, tool_name, status: pending/approved/rejected），支持序列化
- 创建 `agent/approval/ApprovalStore.py`：`ApprovalStore`，持久化 Approval 到 `data/approvals/`
- 创建 `agent/approval/ApprovalManager.py`：`ApprovalManager`，同步模式（CLI input）和异步模式（Gateway），approve/reject/pending list
- 创建 `agent/tools/WorkspaceTools.py`：
  - `SetWorkspaceTool`（set_workspace）：创建工作目录
  - `GetWorkspaceTool`（get_workspace）：获取工作目录路径
  - `UpdateFileTool`（update_file）：创建/覆盖/追加文件
  - `ShellTool`（run_command）：执行 Shell 命令，cwd 校验
  - `DownloadTool`（create_download）：注册文件供 Gateway 下载
- 修改 `agent/runtime/AgentRuntime.py`：新增审批流程 `_executeWithApproval()`，CLI 模式同步等待用户确认，无需审批工具（echo/download/get_workspace）直接执行
- 修改 `Main.py`：注册所有 Workspace Tools，新增 `/approval list/approve/reject` 命令

### 新增/修改文件

- `agent/workspace/Workspace.py`（新增）
- `agent/workspace/PathResolver.py`（新增）
- `agent/workspace/WorkspaceManager.py`（新增）
- `agent/approval/ApprovalRequest.py`（新增）
- `agent/approval/ApprovalStore.py`（新增）
- `agent/approval/ApprovalManager.py`（新增）
- `agent/tools/WorkspaceTools.py`（新增）
- `agent/runtime/AgentRuntime.py`（修改）
- `Main.py`（修改）

### 验证结果

- Workspace 创建/获取，PathResolver 阻止 traversal/absolute 路径
- ApprovalRequest 创建/序列化/恢复
- ApprovalManager 创建 pending / approve / reject 正常
- 不需要审批的工具（echo, download, get_workspace）直接执行
- Update File、Shell 需要审批
- Real API 测试通过

### 注意事项

- Workspace 未设置时，涉及文件的 Tool 返回错误，不自动创建
- CLI 模式使用同步交互审批（input），Gateway 模式使用异步审批
- 未实现 Skill、MCP、Remote Tool

## Step 9 —— Skill System

**完成时间**: 2026-07-06

### 所做工作

- 创建 `agent/skills/Skill.py`：`Skill` dataclass（name, description, instructions, resources, templates, checklists），`toIndexEntry()` 轻量索引，`toContextBlock()` 完整上下文
- 创建 `agent/skills/SkillLoader.py`：`SkillLoader`，从 `skills/<name>/SKILL.md` 加载 YAML frontmatter + Markdown body
- 创建 `agent/skills/SkillRegistry.py`：`SkillRegistry`，扫描 skills/ 目录、加载 Skill、构建 index
- 创建 `agent/skills/SkillUsageTracker.py`：`SkillUsageTracker`，记录 Skill 使用到 `data/skill_usage/` JSONL
- 创建 `agent/tools/SkillTools.py`：`SelectSkillTool`，LLM 通过此 tool 请求加载 Skill
- 创建 3 个示例 Skill：
  - `skills/course-report/SKILL.md`：课程报告生成
  - `skills/material-summary/SKILL.md`：学习资料整理
  - `skills/presentation-outline/SKILL.md`：演示文稿大纲
- 修改 `agent/context/ContextBuilder.py`：增加 Skill Index（轻量）和 Selected Skill（完整），输出顺序 System → Soul → Skill Index → Memory → Selected Skill → Summary → Recent Turns
- 修改 `agent/runtime/AgentRuntime.py`：支持 `skill_name` 参数（explicit skill），增加 `_handleSelectSkill()` 处理 auto skill 选择
- 修改 `agent/runtime/ChatService.py`：新增 `sendWithSkill()` 方法
- 修改 `Main.py`：新增 `/skill list`、`/skill show <name>`、`/skill <name> <task>`、`/skill usage` 命令

### 新增/修改文件

- `agent/skills/Skill.py`（新增）
- `agent/skills/SkillLoader.py`（新增）
- `agent/skills/SkillRegistry.py`（新增）
- `agent/skills/SkillUsageTracker.py`（新增）
- `agent/tools/SkillTools.py`（新增）
- `skills/course-report/SKILL.md`（新增）
- `skills/material-summary/SKILL.md`（新增）
- `skills/presentation-outline/SKILL.md`（新增）
- `agent/context/ContextBuilder.py`（修改）
- `agent/runtime/AgentRuntime.py`（修改）
- `agent/runtime/ChatService.py`（修改）
- `Main.py`（修改）

### 验证结果

- SkillLoader 正确解析 YAML frontmatter + Markdown body
- SkillRegistry 扫描 skills/ 目录，列出全部 3 个 Skill
- Skill Index 轻量（name + description），不包含完整内容
- Explicit Skill：`/skill course-report <task>` 加载 Skill 并注入上下文
- Auto Skill：select_skill Tool 由 LLM 自主调用
- Skill Usage 记录保存到 Session
- Real API 测试通过：LLM 根据 Skill 指令正确调整回答
- Skill 完全复用已有 Runtime（Agent Loop, Approval, Tool Registry）

### 注意事项

- Skill 内容来自本地目录，不硬编码
- Skill Index 每轮自动进入 Context；完整 Skill 内容仅在选中后进入
- Explicit Skill 无需 Approval；Auto Skill 需 Approval（select_skill tool）
- Summary 不保存完整 Skill 内容，Skill 按需重新加载

## WebGUI & Session 功能完善 (Task X)

**完成时间**: 2026-07-07

### Task 1：Session Rename
- `agent/sessions/SessionManager.py`：新增 `renameSession()` 方法（`rename()` 别名），支持重名检测（不自动加序号，返回 False）
- `app/cli/widgets/input_bar.py`：新增 `/session rename <id> <new_name>` 命令
- `app/webgui/index.html`：Session 列表每个项增加 `⋯` 按钮 → 弹出 Context Menu（Rename / Delete）→ Rename 弹出居中对话框
- TUI rename 自动补全（CommandDefinition 已含 `/session rename`）

### Task 2：中文输入（IME Composition）
- `app/webgui/index.html`：新增 `onCompositionStart`/`onCompositionEnd` 处理器，通过 `composingRef` 跟踪 IME 状态
- Enter 键发送前检查 `composingRef.current`：若正在 composition 则跳过发送，仅让 IME 上屏
- 不影响 Enter 发送消息的快捷键逻辑

### Task 3：文件上传（Drag & Drop）
- `app/webgui/index.html`：Conversation 区域新增 `onDragOver`/`onDragLeave`/`onDrop` 处理器
- 拖入时显示 "Drop Files Here" 半透明覆盖层
- 上传使用 `XMLHttpRequest` 支持 `onprogress` 事件 → 显示百分比进度条
- 上传成功后 Conversation 自动插入 "Uploaded: filename" 事件
- 支持点击上传（原有 📎 按钮）和拖拽上传两种方式
- 文件通过 `POST /attachments?session_id=X` 交给 Runtime

### Task 4：Streaming Output
- `gateway/GatewayServer.py`：新增 `POST /chat/stream` SSE 端点
  - 使用 `starlette.responses.StreamingResponse` + `asyncio.Queue`
  - 在后台线程调用 `AgentRuntime.runStream()`，通过 `call_soon_threadsafe` 推送到 async queue
  - 每帧输出 `data: {json}\n\n`（SSE 协议）
  - `_serializeEvent()` 将 RuntimeEvent 转换为 JSON 字典
- `agent/runtime/AgentRuntime.py`：修复 `runStream()` — 现在会为每个工具调用发出 `ToolCallEvent`（之前遗漏）
- `app/webgui/index.html`：客户端使用 `fetch()` + `ReadableStream` 消费 SSE
  - `parseSSE()` 异步生成器逐行解析 SSE 帧
  - `msgReducer` 新增 `widen` action：通过 `useReducer` 只更新最后一条 assistant 消息内容（不重建整个 Conversation）
  - `send()` 函数发送前添加空 assistant 占位消息，流式结束后标记完成
  - 流式期间 assistant 节点脉冲动画 + 闪烁光标指示器
- Runtime 层已经支持 streaming（`StreamDelta`/`StreamEvents`/`chatStream`/`runStream`）— 本任务完成 Gateway 和 WebGUI 层的集成

### Task 5：Sidebar Layout
- `app/webgui/index.html`：左侧 Sidebar 重新排列
  - 顶部：Settings (齿轮图标) → 点击弹出 Settings 空 Dialog（支持 Close）
  - 第二项：Start a Session（虚线边框按钮）
  - 下方：Session List（保持不变，但每项增加了 More 按钮）
- Settings 为 Modal Dialog，标题 "Settings"，内容 "Not yet configured"，支持 Esc 关闭

### 修改模块
- `agent/sessions/SessionManager.py`：新增 `renameSession()`
- `agent/runtime/AgentRuntime.py`：修复流式传输中遗漏的 `ToolCallEvent` 发送
- `app/cli/widgets/input_bar.py`：新增 `/session rename`
- `gateway/GatewayServer.py`：新增 `POST /chat/stream` SSE 端点
- `app/webgui/index.html`：全面重写（rename dialog, IME, drag-drop, streaming SSE, sidebar layout）
- `app/webgui/DesktopApp.py`：无需修改（FRONTEND_PATH 不变）

### 已知问题
- Settings 对话框为空（内容待后续扩展）
- Streaming 期间的 tool calls 在 Gateway 中可以工作，但 Web 端的 tool chips 渲染目前依赖消息历史（非流式插入）；流式 SSE 事件包含 tool_call events，但 `msgReducer` 目前仅处理了 text widen 和 add-tool/add-result，流式插入工具调用需要进一步的 reducer 逻辑完善
- 需要 KDE Plasma + Fcitx5 环境做进一步的中文输入验证（IME 逻辑已实现）

### 下一步计划
- 完善 Gateway 流式传输中的 tool call 实时渲染
- Settings dialog 功能实现


## 中文输入修复 (IME Fix)

**完成时间**: 2026-07-07

### 根因（经并行调研 workflow 本地验证）

**Qt 侧**：pip 安装的 PyQt6-Qt6 wheel 绑定 Qt 6.11.x，其 `platforminputcontexts` 目录只含 `libcompose` 和 `libibus`，**没有 fcitx 插件**。系统 fcitx5 插件（为系统 Qt 6.4.2 编译）ABI 不兼容无法加载。`QT_IM_MODULE=fcitx` 时 Qt 回退到 X11 死键 compose context，fcitx5 候选词无法弹出，中文无法输入。`WA_InputMethodEnabled`/`setFocusPolicy`/chromium flags 均非症结。

**React 侧**：`<textarea value={input} onChange={...}>` 是 controlled。IME composition 期间，App 因 streaming token 频繁重渲染，React `updateWrapper` 在 commit 阶段把 `node.value` 重置回 stale state，打断 fcitx5 候选词选择。

### 修复

**Qt 侧（DesktopApp.py）**：新增 `_ensureImeContext()`，在 QApplication 创建前检测 bundled Qt 的 `platforminputcontexts` 是否含 fcitx 插件；若无且 `QT_IM_MODULE=fcitx`，自动 fallback 到 `QT_IM_MODULE=xim`，通过 fcitx5 的 XIM 前端（`XMODIFIERS=@im=fcitx`）驱动输入法。零安装、自适应。

**React 侧（index.html）**：textarea 改为 **uncontrolled**——`defaultValue=""` + `taRef`，React 不再管理 value。`onChange` 只更新 `hasText`（用于 Send 按钮 disabled 状态）。`send()` 读 `taRef.current.value`，发送后 `taRef.current.value = ""`。彻底消除 React 在 composition 期间重置 value 的可能。同时保留 `nativeEvent.isComposing`/`keyCode===229`/`composingRef` 三重 IME guard 防止 Enter 误发。

### 验证
- bundled Qt `platforminputcontexts` 确认只含 libcompose/libibus（无 fcitx）
- `_ensureImeContext()` 在 `QT_IM_MODULE=fcitx` 下正确 fallback 到 `xim`
- JSX 经 @babel/preset-react 转译通过
- Streaming 端到端正常（39 tokens，含 done）

### 已知限制
- XIM 模式下 preedit（候选词预览）可能在光标附近浮动窗口显示，而非内联；commit 中文到输入框正常工作
- 彻底修复（内联 preedit）需改用系统 Qt（apt python3-pyqt6.qtwebengine）或为 Qt 6.11 编译 fcitx5-qt 插件，需用户操作 venv/apt

## 独立 WebServer (Task: webserver.md)

**完成时间**: 2026-07-07

### 所做工作
- 新增 `app/webserver/` 模块：独立 WebServer，单端口同时提供 Gateway 业务路由 + WebGUI 静态资源
- `app/webserver/server.py`：`createWebServerApp()` 复用 `createGatewayApp`（不重复实现 Gateway），追加：
  - `GET /` 和 `GET /ui` → 返回 `app/webgui/index.html`
  - SPA history-route fallback：非 API/静态路径的 GET 404 返回 index.html（支持前端深链/刷新）
  - API 路径（/chat, /sessions, /attachments, /health, /ui, /static）的 404 返回 JSON，不被 SPA fallback 遮蔽
  - `/static` 挂载 StaticFiles（为未来 JS/CSS 资源预留）
  - 开发模式：`Cache-Control: no-store`；生产模式：`public, max-age=300`
- `app/webserver/main.py`：入口，`--host/--port/--dev` 参数 + `WEBSERVER_HOST/PORT/DEV` 环境变量；脚本启动时自动把项目根加入 sys.path
- `app/webserver/__main__.py`：支持 `python -m app.webserver`
- `app/webgui/index.html`：`API` 改为同源相对路径 `""`，使浏览器（WebServer :8000）与 PyQt6 WebView（DesktopApp :8765）行为完全一致

### 验收
- `python -m app.webserver` 和 `python app/webserver/main.py` 均可启动
- `GET /` 返回完整 WebGUI（React SPA，相对 API）
- `GET /health`、`POST /sessions`、`POST /chat/stream`（SSE 40 tokens）均经 Gateway 路由复用
- `GET /some/spa/route` → SPA fallback 返回 index.html
- `GET /sessions/<bad>` → JSON 404（不被 fallback 遮蔽）
- 前端同源相对 API，WebServer 与 DesktopApp 行为一致
- 开发/生产模式（缓存策略 + 日志级别）

### 修改/新增文件
- `app/webserver/__init__.py`、`__main__.py`、`main.py`、`server.py`（新增）
- `app/webgui/index.html`（API 改相对路径）
