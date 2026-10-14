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

## Settings Dialog + 主题 + 配置持久化 (Task: settings)

**完成时间**: 2026-07-07

### 所做工作
- 新增 `gateway/ConfigRouter.py`：统一的配置读写路由，三个资源端点：
  - `GET/PUT /config/models` → 读写 `config/models.json`（`ModelsConfig{default, models}`）；PUT 写盘后调用 `model_reloader` 重建 LLM 客户端
  - `GET/PUT /config/runtime` → 读写 `config/runtime.json`（`RuntimeConfigPayload{context_compaction_threshold, keep_recent_turns, max_tool_iterations}`）；PUT 后调用 `runtime_config.reload()`
  - `GET/PUT /config/personalize` → 读写 `config/system_prompt.md` + `config/soul.md`（`PersonalizeConfig{system_prompt, soul}`）；PUT 后调用 `context_builder.reload()`
  - 静态方法 `_readJson/_writeJson/_readText` 处理缺文件/解析失败（返回空，不抛异常，保证 GET 永不 500）
- `GatewayServer.createGatewayApp()` 新增 `model_reloader` 形参，实例化 `ConfigRouter(context_builder, runtime_config, model_reloader).createRouter()` 并挂载到 `/config` 前缀
- `app/webgui/index.html` 新增 `SettingsDialog`（4 标签页：Models / Runtime / Personalize / UI）：
  - **ModelsTab**：增删模型条目（provider/base_url/api_key/model），设默认模型；实时 PUT `/config/models`
  - **RuntimeTab**：编辑 context_compaction_threshold / keep_recent_turns / max_tool_iterations；PUT `/config/runtime`
  - **PersonalizeTab**：双 textarea 编辑 system_prompt + soul；PUT `/config/personalize`
  - **UITab**：深色/浅色主题切换
  - 设置入口：header 齿轮按钮触发 `showSettings`
- 主题系统：`:root` 为 Workbench 深色，`[data-theme="light"]` 为 Atelier 浅色，CSS 变量 `--bg/--fg/--ink/--panel/--paper/--petrol/--ember`；`App` 初始化读 `localStorage.getItem("sjtuclaw-theme")`（默认 dark），`setTheme` 写 localStorage + `document.documentElement.setAttribute("data-theme", t)`，`useEffect` 启动时同步 DOM
- `app/cli/runtime/__init__.py`：暴露 `getContextBuilder()` / `getRuntimeConfig()` / `reloadModels()` 给 WebServer/DesktopApp 注入到 ConfigRouter
- `app/webgui/DesktopApp.py`：构造 Gateway 时传入 `model_reloader=reloadModels`

### 关键架构点
- 配置写入后**立即热重载**，无需重启：models → 重建 `LLMClient` 注入 `AgentRuntime`；runtime → `RuntimeConfig.reload()`；personalize → `ContextBuilder.reload()` 重新拼接 system prompt
- ConfigRouter 通过 `context_builder`/`runtime_config`/`model_reloader` 三个回调与运行时解耦，Gateway/WebServer/DesktopApp 三处入口行为一致
- 前端所有 settings tab 均为受控表单 + 即时 PUT，无显式"保存"按钮（改即存）

### 验证
- `GET /config/models` / `GET /config/runtime` / `GET /config/personalize` 返回当前配置
- `PUT` 各端点写盘后对应 reload 回调被调用，运行时立即生效
- Settings 4 标签页切换正常，Models 增删改 + 默认模型切换可保存
- 深/浅主题切换持久化（刷新后保留）

### 修改/新增文件
- `gateway/ConfigRouter.py`（新增）
- `gateway/GatewayServer.py`（接入 ConfigRouter + model_reloader 形参）
- `app/webgui/index.html`（SettingsDialog + 4 tab + 主题系统）
- `app/webgui/DesktopApp.py`（传 model_reloader）
- `app/cli/runtime/__init__.py`（暴露 getters + reloadModels）

## 移除自动创建 Default Session

**完成时间**: 2026-07-07

### 问题
网页端每次启动 / 新建 session 时，`SessionManager` 会自动创建一个名为 `Default` 的空 session，导致 session 列表出现冗余的 Default 项。

### 修复
- `agent/sessions/SessionManager.py`：
  - `_loadExistingSessions()`：磁盘无 session 时 `_current_session_id = None`（允许零 session 状态），不再调用 `self.new()` 自动建 Default
  - `delete()`：删除最后一个 session 后 `_current_session_id = None`，不再自动建 Default
  - 保留 `renameSession()` 别名 + 重名检测
- 前端无 session 时显示空态，由用户主动 `POST /sessions` 创建

### 验证
- 启动后 session 列表为空（无 Default）
- 删除全部 session 后回到空态，不自动重建 Default

### 修改/新增文件
- `agent/sessions/SessionManager.py`

## Default Model 变更通知后端即时更新 model 参数

**完成时间**: 2026-07-07

### 问题
在 Settings → Models 切换默认模型后，仅写盘 `models.json`，但 `AgentRuntime` 仍持有旧 `LLMClient`，下一次对话仍用旧 model 参数，需重启才生效。

### 修复
- `agent/runtime/AgentRuntime.py`：新增 `setLlmClient(llm_client: LLMClient) -> None`，运行时替换活跃客户端（`runStream`/`run` 后续调用即用新 client）
- `app/cli/runtime/__init__.py`：`reloadModels()` 重读 `config/models.json` → 构造新 `LLMClient` → `agent_runtime.setLlmClient(...)` → 更新 `_model_name = f"{type}:{model}"`；失败时返回旧 `_model_name` 不破坏运行时
- `gateway/ConfigRouter.py`：`PUT /config/models` 写盘后调用 `model_reloader()`（即 `reloadModels`），重建活跃 LLM 客户端，立即生效
- 前端 SettingsDialog ModelsTab 改默认模型后即时 PUT，后端即时重建客户端

### 验证
- 切换默认模型后 `getModelName()` 返回新值（如 `anthropic:test-model`）
- 同一运行时实例内 `AgentRuntime._llm_client` 被替换为基于新模型的 `LLMClient`，无需重启

### 修改/新增文件
- `agent/runtime/AgentRuntime.py`（setLlmClient）
- `app/cli/runtime/__init__.py`（reloadModels 重建客户端）
- `gateway/ConfigRouter.py`（PUT /config/models 触发 model_reloader）

## Workspace First：Session 创建时绑定 Workspace 且永久不可变

**完成时间**: 2026-07-07

### 目标
SJTUClaw 改为 Workspace First 工作模式：每个 Session 在创建时绑定一个真实文件夹作为 Workspace，此后整个生命周期不可修改。需要其他 Workspace 时新建 Session，而非修改已有 Session。

### 关键设计决策
- **浏览器选择框不可行**：浏览器安全限制下 `webkitdirectory`/`showDirectoryPicker()` 都拿不到真实绝对磁盘路径。经确认采用**路径文本输入 + 后端校验存在性**方案，绑定真实文件夹（如 `/project/backend`），Agent 直接读写真实文件。
- **Workspace 是 Session 的组成部分**（非用户设置）：持久化在 Session JSON 中，不是独立配置。
- **不可变性在三层保证**：Session 模型无 setter、WorkspaceManager 拒绝重绑、API `PATCH` 用 `extra="forbid"` 拒绝 workspace 字段。

### 所做工作

**数据模型与持久化**
- `agent/sessions/Session.py`：新增 `workspace_path` 字段（构造参数），**仅 getter 无 setter**（模型层不可变）。
- `agent/sessions/SessionStore.py`：save/load 持久化 `workspace_path`。
- `agent/sessions/SessionManager.py`：
  - `new(workspace_path, title)` —— 必须传入存在的目录路径，否则 `ValueError`。不再有无参 `new()`。
  - `_loadExistingSessions()` 跳过无 workspace 的历史 Session（stderr 警告），保证"不存在未绑定 Workspace 的 Session"。

**Workspace 管理**
- `agent/workspace/WorkspaceManager.py` 重写：
  - `bindWorkspace(session_id, root_path)` —— 校验目录存在，绑定真实文件夹；**已绑定则拒绝重绑**（`WorkspaceManagerError`）。
  - `ensureBound(session_id, root_path)` —— 幂等；进程重启后由 AgentRuntime 调用，依据 Session 持久化的路径重建内存绑定（不替换已存在绑定）。
  - 移除原 `setWorkspace`（系统沙箱目录创建）与 `WORKSPACES_ROOT`。

**工具（全部作用于当前 Session Workspace）**
- `agent/tools/WorkspaceTools.py` 重写：
  - 新增 `ReadFileTool`（`read_file`）、`SearchFileTool`（`search_file`， bounded walk + 跳过 node_modules/.git/二进制文件）。
  - `UpdateFileTool` → `WriteFileTool`（`write_file`，overwrite/append）。
  - 保留 `GetWorkspaceTool`/`ShellTool`/`DownloadTool`；**移除 `SetWorkspaceTool`**（违反不可变）。
  - 所有工具通过 `getResolver(session_id)` 解析路径，PathResolver 拒绝绝对路径/穿越/符号链接逃逸 —— 工具无法跨 Workspace 工作。

**Runtime**
- `agent/runtime/AgentRuntime.py`：`run`/`runStream` 在 switch 后调用 `ensureBound`，确保工具总有 resolver（覆盖重启场景）。
- `agent/approval/ApprovalManager.py`：`approved_direct` 移除 `set_workspace`，新增只读 `read_file`/`search_file`（无需审批）；`write_file`/`run_command` 仍需审批。

**API**
- `gateway/GatewaySchemas.py`：`SessionCreateRequest` 新增必填 `workspace`；`SessionUpdateRequest` 加 `model_config = ConfigDict(extra="forbid")`（含 workspace 的 PATCH 返回 422）；`SessionResponse` 新增 `workspace`。
- `gateway/SessionRouter.py` 重写：`createSession` 调 `new(req.workspace, req.title)`（400 on invalid）+ `bindWorkspace`；`listSessions`/`getSession`/`updateSession` 均返回 workspace；PATCH 因 extra=forbid 拒绝 workspace。
- `gateway/WorkspaceRouter.py`（新增）：`GET /workspace/validate?path=` 返回 `{valid, exists, is_dir, resolved}`，供前端实时校验。
- `gateway/GatewayServer.py`：`createGatewayApp` 新增 `workspace_manager` 形参，挂载 SessionRouter（传 wm）与 WorkspaceRouter。

**WebUI（`app/webgui/index.html`，沿用 Workbench/Atelier 设计系统）**
- 新增 `WorkspaceDialog`：Serif 标题 "Where does this session live?" + Mono 路径输入 + 实时校验读数（petrol ✓ exists·directory / ember 错误）+ "The agent reads and writes files here. It can't be changed later." 提示。Create 按钮在校验通过前禁用；Cancel 不发请求、不创建 Session。
- "Start a Session" 与技能卡片（无 session 时）均打开 WorkspaceDialog → 校验通过 → `POST /sessions {workspace, title}` → 进入聊天。
- Topbar 三栏：左 session 标题、**中央 workspace 路径**（Mono + 📁 + petrol 左规则芯片，绝对居中）、右 status。点击历史 Session 直接加载其 workspace（无重新选择提示）。
- Sidebar session 项两行：标题 + `📁 basename`（Mono，muted，title 显示全路径），区分不同 Workspace。
- **全 UI 无 Change/Switch/Edit/Reset Workspace 入口**；Settings 无 workspace 标签；右键菜单仅 Rename/Delete。

**接线**
- `app/cli/runtime/__init__.py`：工具注册改为 GetWorkspace/ReadFile/WriteFile/SearchFile/Shell/Download（移除 SetWorkspace/UpdateFile）。
- `app/webserver/server.py` 与 `app/webgui/DesktopApp.py`：构造 Gateway 时传入 `workspace_manager=getWorkspaceManager()`。

### 验证（全部通过）
- 后端不变量脚本 `/tmp/test_workspace.py`：9/9（创建必填 workspace、拒绝不存在路径、绑定真实文件夹、重绑拒绝、read/write/search 工具用 session workspace、无 workspace 报错、持久化往返、历史无 workspace Session 被跳过、UpdateRequest 拒绝 workspace）。
- API 验收脚本 `/tmp/test_workspace_api.py`（FastAPI TestClient）：12/12（无 workspace→422、无效路径→400、有效→200 且返回 workspace、list/get 含 workspace、rename→200、PATCH workspace→422、validate 真假路径、重绑拒绝、无未绑定 Session）。
- 真实 WebServer E2E（port 8137）：`/health`、`/workspace/validate`（真/假路径）、`POST /sessions`（返回 workspace）、`GET /sessions/{id}`（workspace 回显，无重新选择）、`PATCH` workspace→422、rename→200、DELETE→200。历史 legacy Session 启动时被正确跳过。
- JSX 经 `@babel/standalone` preset-react 转译通过（无语法错误）。

### 已知影响
- **TUI 暂不支持**（按用户要求 "先放弃支持 TUI"）：`SessionManager.new()` 签名变为必填 workspace，`app/cli/widgets/input_bar.py`、`app/cli/app.py` 的 `sm.new()` 调用会报错；Web 路径不受影响（不导入 TUI 模块）。

### 修改/新增文件
- `agent/sessions/Session.py`、`SessionStore.py`、`SessionManager.py`
- `agent/workspace/WorkspaceManager.py`（重写）
- `agent/tools/WorkspaceTools.py`（重写）
- `agent/runtime/AgentRuntime.py`、`agent/approval/ApprovalManager.py`
- `gateway/GatewaySchemas.py`、`SessionRouter.py`（重写）、`WorkspaceRouter.py`（新增）、`GatewayServer.py`
- `app/cli/runtime/__init__.py`、`app/webserver/server.py`、`app/webgui/DesktopApp.py`
- `app/webgui/index.html`（WorkspaceDialog + topbar/workspace 读数 + sidebar hint）

## 修复：打开网页加载历史对话并定位到末尾

**完成时间**: 2026-07-08

### 根因（两个）
1. **聊天后未持久化**：`AgentRuntime.run`/`runStream` 只在内存里 `conversation.addMessage(...)` + `session.touch()`，从不落盘；Gateway 的 `/chat`、`/chat/stream` 也不保存。磁盘证据：真实 session `aafa3055` 的 `msg_count=0`。服务器重启后历史全部丢失。
2. **打开时不自动选中 Session**：`App` 仅 `loadSessions()` 拉列表，不选任何 session，直接显示 Hero 空态，看不到历史。

### 修复
- `agent/sessions/SessionManager.py`：新增 `save(session_id) -> bool`，单 session 落盘。
- `agent/runtime/AgentRuntime.py`：新增 `_touchAndPersist(session, session_id)`（`session.touch()` + `session_manager.save(session_id)`）；将原所有 `session.touch()` 调用点（run/runStream 共 6 处）与添加用户消息后（2 处）统一替换为 `_touchAndPersist`。于是：用户消息一加入立即落盘（即便随后 LLM 调用挂起/失败也不丢用户输入），每个 tool 轮次与最终回复结束时再次落盘。覆盖所有调用方（Web /chat、/chat/stream、Scheduler、ChatService）。
- `app/webgui/index.html`：
  - 新增自动选中 effect：首次加载 `sessions` 有值且 `currentId` 为空时，按 `updated_at` 降序取最近一个 session 调 `switchSession` 加载其历史；`currentId` 非空时不触发（不干扰用户当前会话）。
  - 滚动到底部 effect 改用 `requestAnimationFrame` 延后一帧，确保新加载/流式消息完成布局后再 `scrollTop = scrollHeight`，稳定定位到最后一次对话末尾。

### 验证（全部通过）
- `py_compile` 通过；`AgentRuntime` 中 `_touchAndPersist` 定义 1 次、调用 8 次、原始 `session.touch()` 仅剩方法体内 1 处（无递归）。
- 持久化往返：内存加 2 条消息 -> `save` -> 新 `SessionManager` 重载 -> 2 条消息（user/assistant）内容完整。
- JSX 经 `@babel/standalone` preset-react 转译通过。
- 真实 WebServer E2E（port 8138）：创建 session（msg_count=0）-> `POST /chat/stream`（LLM 回复 "Hello!"）-> 磁盘 session 文件 msg_count=2（user+assistant）-> `GET /sessions/{id}` 返回 2 条历史 + workspace。

### 修改/新增文件
- `agent/sessions/SessionManager.py`（save 方法）
- `agent/runtime/AgentRuntime.py`（_touchAndPersist + 全部 touch 点持久化）
- `app/webgui/index.html`（自动选中最近 session + rAF 滚动到底部）

---

## Step 8 Tool 功能核对与补齐（README §8.1-§8.3）

### 背景
核对 STEP8.md / README §8.2-§8.3 要求的工具集是否已实现。此前 Workspace First 改造时把旧 `update_file` 改名为 `write_file`（覆盖/追加），且 `run_command` 为无状态、缺 `new_shell`，`edit_file`/`create_file`/`overwrite_file`/`copy_attachment_to_workspace` 均缺失。

### 缺口与实现
- **Update Tool（README §8.2，三类能力）**：新增 `create_file`（新建，已存在则报错）、`overwrite_file`（整体覆盖，缺失则创建）、`edit_file`（find/replace：默认 old_string 须唯一，`replace_all` 全量替换；空/相同/未找到/不唯一均报错）。移除非 README 规范名的 `write_file`。三者均经 `PathResolver` 沙箱，需审批。
- **Shell Tool（README §8.3）**：新增 `ShellManager`（per-session shell 状态）+ `new_shell`（关闭旧 shell、cwd=workspace 根）；重写 `run_command` 为有状态可复用——cwd、导出环境变量、source 结果跨调用持久化（状态文件存于 `data/shells/<session_id>/`，每次 `bash -c` 前 source env、后用 `declare -px` 与 `pwd` 回收）；执行前后均校验 cwd 在 workspace 内，越界即终止 shell 并报错；无 shell 时提示先 `new_shell`；超时分支安全处理 bytes/str。
- **Attachment Tool（README §8.1.6）**：新增 `copy_attachment_to_workspace`，经 `AttachmentStore.getPath` 只读当前 session 附件（跨 session 不可能），目标路径经 `PathResolver` 沙箱。
- **附件存储共享**：把 `AttachmentStore`/`AttachmentIndex` 提升为 runtime 单例（`getAttachmentStore()`/`getAttachmentIndex()`），`server.py`、`DesktopApp.py` 改用单例，确保工具读取的与网关上传的是同一实例。
- **审批白名单**：`approved_direct` 收敛为 `echo/get_workspace/select_skill/read_file/search_file/create_download`；新增写工具与 `run_command`/`new_shell`/`copy_attachment_to_workspace` 均需审批。
- **提示词**：`prompts/webserver.md` 工具段由 `write_file` 更新为 `create_file/overwrite_file/edit_file/run_command`。

### 验收
- `tests/test_step8_tools.py` 28/28 通过：create/overwrite/edit 全路径、沙箱（`..`/绝对路径拒绝）、new_shell+run_command 复用（cwd/env 持久化）、cwd 越界终止、无 shell 报错、超时不崩、copy_attachment 成功/跨 session 失败/越界失败/缺失失败、read/search/download/get_workspace smoke。
- 集成校验：runtime 构建成功，12 个工具全部注册；审批门控分类正确（6 写工具需审批、6 只读直接执行）。
- 非交互(web)模式下 `_executeWithApproval` 记录 pending 后照常执行，网关不因待审批挂起。

### 修改/新增文件
- `agent/tools/WorkspaceTools.py`（重写：新增 CreateFile/OverwriteFile/EditFile、ShellManager+NewShell/RunCommand、CopyAttachment；移除 WriteFile/旧 ShellTool）
- `app/cli/runtime/__init__.py`（AttachmentStore/ShellManager 单例 + getters；注册新工具）
- `app/webserver/server.py`、`app/webgui/DesktopApp.py`（共享附件单例）
- `agent/approval/ApprovalManager.py`（白名单与注释）
- `prompts/webserver.md`（工具名）
- `tests/test_step8_tools.py`（新增）
- `doc/api-reference-step8.md`、`doc/architecture-step8.md`（刷新）

---

## 分支整理：ui 分支保留 cli/webgui，master 删除（commit 5ee5df7）

### 背景
审计 README 后，按用户要求把 UI 层从 master 剥离：新建 `ui` 分支保留 `app/cli/`（TUI）与 `app/webgui/`（WebGUI）待后续修改；master 删除它们，成为纯核心。

### 做法
- `git branch ui`（于 76ec6a7，保留 cli+webgui 完整）。
- 把核心运行时桥接 `app/cli/runtime/__init__.py` 迁到 `app/runtime/__init__.py`（更新 docstring，去掉 CLI/Textual 措辞）。
- 更新 `app/webserver/main.py`、`app/webserver/server.py` 引用 `app.runtime`。
- 删除 `app/cli/`、`app/webgui/`、`Main.py`（已失效旧 CLI 入口，导入已删除符号）、顶层空 `cli/`。
- `app/webserver/server.py` 改为纯 API（移除 index.html 静态服务、SPA fallback、`/static` 挂载；`/` 返回 JSON 信息）。

### 验收
- `py_compile` + `from app.runtime import ...` 通过；`buildRuntime()` 注册 12 工具；`tests.test_step8_tools` 28/28 通过。
- 无残留 `app.cli`/`app.webgui`/`from Main` 引用。

---

## Step 5 缺失功能补齐（commit 4137e7d）

### 缺口与实现（README §5.3/§5.4/§5.7/§5.8）
- **只读工具**：新增 `current_time`（ISO 8601 当前时间）、`list_dir`（列 workspace 目录条目，默认根，经 PathResolver 沙箱）。Step 5 现满足"至少 3 个只读 tool"。
- **safety_level 字段**：`ToolDefinition` 新增 `safety_level`（`read_only`/`write`/`shell`，默认 read_only）；写工具标 `write`、shell 工具标 `shell`。
- **参数校验**：`ToolExecutor` 执行前按 tool schema 校验 `required` + 基本类型，失败返回明确错误 ToolResult（不盲信模型输出，README §5.3.3/§5.7.4）。无新增依赖。
- **迭代上限修正（README §5.8）**：移除总迭代上限 `max_tool_iterations`，改为 `while True`（直到 final）；单轮 tool 批量上限 `max_tool_calls_per_turn`（默认 5，`response.tool_calls[:per_turn_cap]`）。`RuntimeConfig`/`runtime.json`/`ConfigRouter` 同步改名；新增可追踪 `config/runtime.example.json`。

### 验收
- `tests/test_step5_tools.py` 9/9：current_time、list_dir（根/子目录/穿越拒绝）、参数校验（缺 required/类型错/合法通过）、per_turn_cap 配置。
- 集成：14 工具注册；safety_level 分类正确；`current_time`/`list_dir` 免审批、`create_file` 需审批。

### 修改/新增文件
- `agent/tools/ToolDefinition.py`（safety_level）
- `agent/tools/WorkspaceTools.py`（current_time、list_dir、各工具 safety_level）
- `agent/tools/ToolExecutor.py`（参数校验）
- `agent/context/RuntimeConfig.py`、`config/runtime.json`、`config/runtime.example.json`、`gateway/ConfigRouter.py`（max_tool_calls_per_turn）
- `agent/runtime/AgentRuntime.py`（while True + per-turn cap）
- `agent/approval/ApprovalManager.py`、`app/runtime/__init__.py`（注册新工具 + 白名单）
- `tests/test_step5_tools.py`（新增）

---

## Step 8 缺失功能补齐（commit 0fc152b）

### 缺口与实现（README §8.4/§8.5/§8.6）
- **Download API**：新增共享 `DownloadRegistry`（`gateway/DownloadRegistry.py`），`DownloadTool` 改为注入该 registry（不再用私有 dict）；Gateway 新增 `GET /downloads`、`GET /downloads/{id}`（`gateway/DownloadRouter.py`），可真正下载 `create_download` 注册的 workspace 文件。
- **Approval API**：Gateway 新增 `GET /approvals`、`GET /approvals/{id}`、`POST /approvals/{id}/approve`、`POST /approvals/{id}/reject`（`gateway/ApprovalRouter.py`）。Gateway 只展示/收集决定，不执行 tool。
- **Approval Timeout**：`ApprovalManager` 新增 `expireDue()`（懒过期，默认 300s），在 `listAll`/`listPending`/`get` 前触发，把超时 pending 置 `expired`。
- **Reject reason**：`ApprovalRequest` 新增 `reason` 字段（toDict/fromDict 同步）；`ApprovalManager.reject(id, reason="")`、Approval API reject 接收 `{reason}`；CLI 拒绝也记录原因。
- **接线**：`DownloadRegistry` 为 runtime 单例（`getDownloadRegistry()`），webserver 把 `download_registry` + `approval_manager` 传入 `createGatewayApp`。

### 验收
- `tests/test_step8_gateway.py` 9/9：approval list/empty、reject-with-reason、approve、404、timeout 过期、download 经 registry 下载、404、list、`DownloadTool` 注册后可经 Gateway 下载。
- 全量 `tests.test_step8_gateway + test_step8_tools + test_step5_tools` 46/46 通过。
- 完整 webserver app OpenAPI 含 `/approvals` ×4、`/downloads` ×2、`/attachments`、`/sessions`、`/config/*`、`/workspace/validate`、`/chat`、`/health`。
- 注：网关非交互模式审批仍为"记录 pending 后照常执行"（不挂起，符合 README §8.6）；真正的"执行前阻塞-恢复"异步模式留作后续。

### 修改/新增文件
- `gateway/DownloadRegistry.py`、`gateway/DownloadRouter.py`、`gateway/ApprovalRouter.py`（新增）
- `gateway/GatewayServer.py`（挂载两路由 + 新参数）
- `agent/approval/ApprovalRequest.py`（reason）、`ApprovalStore.py`（listAll）、`ApprovalManager.py`（timeout/reject reason/expireDue/listAll）
- `agent/tools/WorkspaceTools.py`（DownloadTool 注入 registry，移除未用 uuid 导入）
- `app/runtime/__init__.py`（DownloadRegistry 单例 + getter + 注入）、`app/webserver/server.py`（传 download_registry/approval_manager）
- `tests/test_step8_gateway.py`（新增）、`tests/test_step8_tools.py`（适配 DownloadTool 新签名）

---

## 统一 Slash Command 框架（Runtime 层）

### 目标
所有前端共用 Runtime 层 `/` 命令系统；Runtime 注册/搜索/解析/补全/分发并产出统一
Intent；Gateway 负责 FS 访问与 RPC；前端只展示与交互。实现 `/session new`（Intent）+
workspace 路径补全，并补齐 README §2.5 要求的完整 `/session` 命令集。

### 设计要点
- **分层**：Runtime（`app/runtime/commands/`，无 UI/无 FS）+ Gateway（`LocalDirectoryLister`
  唯一 FS 访问 + `/commands` RPC）+ 前端（展示/履约）。Gateway->Runtime 单向；`PathCompleter`
  依赖 `DirectoryLister` 协议，`LocalDirectoryLister` 在 bridge 注入。
- **Intent 模型**：Runtime 只解析+产出 Intent，前端履约。`/session new` 无参->
  `CreateSessionIntent(None,None)`->复用 `WorkspaceDialog`；有 `--workspace`->直接 `POST /sessions`。
  `list/switch/rename/delete` 各产出 Intent，前端复用既有 `switchSession/renameSession/deleteSession/loadSessions`。
- **`--workspace` 不设 required**：硬校验在 `POST /sessions`->`SessionManager.new`（400）；
  命令参数层 `required` 仅软提示，否则无参分发会被解析拒绝、无法触发对话框兜底。
- **路径补全**：`~`/相对/绝对、仅目录、保留 `~`、OS 分隔符感知；故意 FS-wide（创建期无绑定）；
  会话内 tool 路径仍由 `PathResolver` 沙箱化。
- **补全引擎**：命令名/子命令/flag 名/flag 值（路径）；模糊匹配（子序列+前缀/连续加分）。
- **Web UX**：`/` 弹 `CommandPopup`（Tab 补全/↑↓/Esc/Enter 分发）；为零会话可用，composer
  始终启用，无会话发普通消息时提示。创建逻辑统一为 `createSession()`（对话框+直接创建共用）。

### 新增文件
- `app/runtime/commands/`：`CommandModels`、`DirectoryLister`、`FuzzyMatcher`、`Completer`
  （`PathCompleter`）、`SlashCommand`、`CommandParser`、`CommandRegistry`、`SessionCommands`、`__init__`。
- `gateway/LocalFilesystemAccessor.py`（`LocalDirectoryLister`）、`gateway/CommandRouter.py`（3 个 RPC）。
- `tests/`：`test_fuzzy_match`、`test_command_parser`、`test_command_registry`、`test_path_completion`、
  `test_local_filesystem_accessor`、`test_command_router`（共 70 用例）。
- `doc/api-reference-commands.md`。

### 修改文件
- `app/runtime/__init__.py`：`CommandRegistry` 单例 + `getCommandRegistry()` + `PathCompleter` 注入。
- `gateway/GatewayServer.py`：`createGatewayApp` 新增 `command_registry` 参数（guarded include）。
- `app/webserver/server.py`：传 `command_registry` + `/commands` 加入 `_API_PREFIXES`。
- `app/webgui/DesktopApp.py`：`serveGateway` 传 `command_registry`。
- `app/webgui/index.html`：`CommandPopup`、`scheduleComplete`/`dispatchSlashCommand`/`submitInput`、
  `WorkspaceDialog` 改 `createSession`+`initialPath`/`initialTitle`、composer 始终启用。

### 验收
- 6 个新测试模块 70/70 通过；既有 `test_step5_tools + test_step8_tools + test_step8_gateway` 46/46 通过。
- Babel 转译 `index.html` 通过；TestClient 验证 `/commands/search|complete|dispatch` 返回正确 Intent。

### 暂未实现（deferred，需新建 router/端点，不注册解析桩）
- `/memory`（需 `MemoryRouter`）、`/skill`（需 `SkillRouter` + agent-loop 分发）、`/compact`
  （可选 §4.8，需 `compactNow` + 端点）、`/exit`（CLI 进程控制，master 无 CLI）。
- 详见 `doc/api-reference-commands.md`「重要设计说明」。

---

## Slash 命令补全：/memory、/compact、/skill、/exit

### 目标
实现 README 要求的其余 4 类斜杠命令（`/exit`、`/memory`×3、`/compact`、`/skill`×4）。
web 端忽略 `/exit`（no-op，仅提示）。

### 设计要点
- **result-返回型直接执行**：`/memory add|list|delete`、`/compact`、`/skill list|show|usage` 的
  `resolve` 直接调 Runtime 组件（`MemoryStore`/`CompactionManager.compactNow`/`SkillRegistry`/
  `SkillUsageTracker`）返回 `CommandOutcome(kind="result")`；`/commands/dispatch` 直接回传，**无需新 router**。
- **会话级命令**：`/compact`、`/skill usage`、`/skill <task>` 需当前会话。`ParsedCommand` 新增
  `session_id`；`CommandRegistry.dispatch(input, session_id)` 注入；`/commands/dispatch` body 加 `session_id`。
- **`/skill <name> <task>` 复用 chat 流**：emit `SkillRunIntent(skill_name, task)`，前端以
  `send(task, skill_name)` 调 `/chat/stream`；`ChatRequest` 加 `skill` 字段，`/chat`、`/chat/stream`
  传 `skill_name=req.skill` -> `AgentRuntime.run/runStream(skill_name=...)`（§9.3 显式 skill）。
- **显式 skill 用法记录**：`AgentRuntime.run/runStream` 在显式 skill 加载成功时记
  `SkillUsageRecord(source="explicit", user_task=...)`；新增 `usageTracker()` getter 供 `/skill usage`。
- **`/compact`**：`CompactionManager.compactNow(session)` 强制压缩（忽略 token 阈值），遵循 §4.7
  （摘要失败不推进 `compacted_up_to`、不删旧消息），返回 `{compacted, recent, summary}`。
- **`/exit`**：Runtime 注册并解析；resolve 返回 result 提示「CLI 命令，web 端无效果」--web 不执行退出。
- **子命令补全**：`complete()` 新增「extender 子命令」建议（`/skill ` -> list/show/usage）。

### 新增/修改文件
- 新增：`app/runtime/commands/{MemoryCommands,CompactCommands,SkillCommands,ExitCommands}.py`、
  `tests/test_command_families.py`。
- 修改：`CommandModels`（`SkillRunIntent` + `ParsedCommand.session_id`）、`CommandRegistry`
  （`dispatch(session_id)` + 子命令补全）、`CompactionManager`（`compactNow`）、
  `AgentRuntime`（显式 skill 记录 + `usageTracker()`）、`GatewaySchemas`（`ChatRequest.skill`）、
  `GatewayServer`（`/chat`、`/chat/stream` 传 `skill_name`）、`CommandRouter`（dispatch `session_id`）、
  `app/runtime/__init__.py`（注册 4 类命令）、`app/webgui/index.html`（`add-cmd` 结果卡片 +
  `SkillRunIntent` 履约 + `send(skill)`）、`doc/api-reference-commands.md`。

### 验收
- `tests/test_command_families.py` 24/24（memory add/list/delete、compact 压缩/无操作/会话校验/**摘要失败报错且不删旧消息**、
  skill list/show/usage/run、exit、子命令补全、router session_id 分发）。
- 全量 143/143 通过；Babel 转译通过。
- 对抗式审查修复 2 个真实缺陷：(1) `/compact` 摘要失败不再伪装成「无需压缩」成功--`compactNow` 返回 `failed` 标志，
  `_compact` 据此返回 `error`（§4.7：`compacted_up_to` 不推进、不删旧消息）；(2) slash 分发双重进入防护--`dispatchSlashCommand`
  顶部同步清空文本框（同 `send`）+ `dispatchingRef` 跨 async 守卫 + `submitInput` 检查，错误时恢复输入；避免 `/skill <task>` 双 Enter 触发两个并发 `/chat/stream`。
- 至此 README 要求的 14 条斜杠命令（`/exit`、`/session`×5、`/memory`×3、`/compact`、`/skill`×4）全部实现；
  `/exit` 在 web 端为 no-op。

---

## 统一文件输入：`/file` + Attachment（修「附件不进 LLM」）

### 背景
网页 attach a file 仅把字节存盘，`ContextBuilder` 不注入附件信息 -> LLM 对附件毫无感知（违反 §6.5）。
且 web 上传与未来 `/file` 是两套流程。改为统一抽象。

### 设计要点
- **核心只认 `Attachment`**（`agent/attachments/`）：`Attachment`（含 `source`/`original_path`）、
  `AttachmentService` 协议（`createAttachment`/`list`/`get`/`loadContent`/`delete`）、`FileReader` 协议（`read`/`detectMime`）。
  核心不 import Gateway、不含 Web/CLI 平台逻辑。
- **Gateway 实现**：`AttachmentIndex` 实现 `AttachmentService`（封装 `AttachmentStore`，补 `source`/`original_path`）；
  `LocalFileReader` 实现 `FileReader`。bridge 注入。
- **统一漏斗 `createAttachment`**：web 上传/paste/拖拽（`POST /attachments?source=`）与 `/file <path>`
  （`FileReader.read`->`createAttachment`）共用；`source` 标 provenance，`original_path` 记 `/file` 路径。
- **`/file <path>`**（会话级 result）：`FileReader` 读本地路径->注册 Attachment（`source=file_command`）。
  用户自行上传，**不走 approval、不进 workspace**；路径补全用 `PathCompleter(dirs_only=False)`（补全文件）。
- **持久化**：元数据落盘 `data/sessions/<sid>/attachments/index.json`（启动 `_loadAll` 加载）；字节本在磁盘。重启不丢、无孤儿。
- **进入 LLM**（§6.5，根因修复）：`ContextBuilder` 注入 `[Attachments]` 清单（含 source/path）+ 小文本（≤12KB、text/*）内联；
  二进制/大文件走清单 + `copy_attachment_to_workspace` + `read_file`。
- **路径补全扩展**：`DirectoryLister.listEntries` 返回 `(name,is_dir)`；`PathCompleter(dirs_only=...)`（True=目录/--workspace，
  False=文件/`/file`，文件不加尾分隔符）；`CommandRegistry.complete` 新增「位置参数值补全」（`/file <path>`）。
- **前端**：`uploadFile(file, source)`；`onFileInput`=web_upload、`onDrop`=drag_drop、新增 `onPaste`=paste。
  `/file` 经 `/commands/dispatch`（result 卡片）+ `/commands/complete`（路径补全）。

### 新增/修改文件
- 新增：`agent/attachments/{Attachment,AttachmentService,FileReader,__init__}.py`、`gateway/LocalFileReader.py`、
  `app/runtime/commands/FileCommands.py`、`tests/test_file_attachment.py`。
- 修改：`gateway/AttachmentStore.py`（`AttachmentIndex` 增 `createAttachment`/`list`->Attachment/`loadContent`/`index.json` 持久化）、
  `gateway/AttachmentRouter.py`（`createAttachment` + `source`）、`gateway/GatewaySchemas.py`（`source`/`original_path`）、
  `app/runtime/commands/{DirectoryLister,Completer,CommandRegistry}.py`（`listEntries`/`dirs_only`/位置参数补全）、
  `gateway/LocalFilesystemAccessor.py`（`listEntries`）、`agent/context/ContextBuilder.py`（附件注入+内联）、
  `app/runtime/__init__.py`（`LocalFileReader`+文件 `PathCompleter`+`/file` 注册+`cb.setAttachmentService`）、
  `app/webgui/index.html`（`uploadFile(source)`+`onPaste`）、`doc/api-reference-commands.md`。
- 测试更新：`test_path_completion`/`test_local_filesystem_accessor`/`test_command_registry`（`listDirectories`->`listEntries`）。

### 验收
- `tests/test_file_attachment.py` 18/18（持久化重启、LocalFileReader、文件补全、`/file` 命令、位置参数补全、ContextBuilder 注入/内联）。
- 全量 161/161 通过；Babel 转译通过。
- 端到端：web 上传(`source=drag_drop`) + `/file`(result) 两者都进入 `[Attachments]` 上下文块（含 source/path + 文本内联）。
- 对抗式审查修复 5 个真实缺陷：(1) `CopyAttachmentTool` 改用 `AttachmentService.loadContent`（去除 agent 核心对 gateway `AttachmentStore`/`getPath` 的依赖）；(2) `_persist` 原子写（temp+`os.replace`）+ 失败抛错+回滚（不再静默丢、不再截断 corrupt）；(3) `delete` 先持久化元数据再删字节（失败留一致状态，不产生 phantom）；(4) `--flag=value` 补全：含 `=` 的 token 不再误判为待补值 flag，used 集合按 `=` 归一；(5) paste/拖拽处理器从 `.conversation` 移到 `.main`（textarea 粘贴/拖拽现在生效，不再让浏览器导航到 file://）。另修两个 minor：`/file` 后刷新附件 chip 列表；非 UTF-8 文本（Latin-1）也能内联（`errors=replace`）。


---

## 架构审计整改（14 项）

对系统做了 5 方向（attachment / slash / session 生命周期 / runtime-gateway 解耦 / 重复代码）对抗式审计，按价值排序逐项整改，14 项中完成 13 项（R11 延后，见末尾）。共 ~16 个提交、181 tests 通过。

- **R1b 阻塞式审批闸门（§8.5，#1）**：web 模式下 `_executeWithApproval` 此前不等待用户即执行写/shell 工具（违反 §8.5）。改为创建审批后 `waitForDecision` 阻塞，新增 `ApprovalRequiredEvent`（SSE）+ 前端审批横幅；批准才执行 + `markExecuted`（无 phantom pending）；拒绝/超时不执行。阻塞+超时本身安全（未批准即不执行）。
- **R1a 审批来源单一化**：`requiresApproval` 由硬编码工具名白名单改为 `ToolDefinition.safety_level`（单一真相源）。
- **R5 `read_attachment` 工具**：read_only、无需 workspace/审批，经 `AttachmentService.loadContent` 读取（文本解码截断、二进制摘要），消除「读附件必须 copy 到 workspace」的抽象泄漏。
- **R2 附件参与 compaction**：附件改为一次性注入 conversation（SystemMessage），由 `presented_attachment_ids`（持久化在 Session）去重；不再每次 build 重读重内联，且可被 compaction 压缩。
- **R3 统一 agent loop**：`run`/`runStream` 两份重复循环合并为 `_prepare`+`_callLLM`+`_runLoop`（`on_event=None` 即非流式）；消除 select_skill 处理分歧与 8 处 `[:per_turn_cap]` 重复。
- **R4 服务端 IntentExecutor**：`/session list|switch|rename|delete` 由 `IntentExecutor` 在服务端履行（返回带 `intent_kind` 的 result），前端仅同步本地状态；`create_session`（对话框）/`skill_run`（流式）仍为 Intent。前端不再重复命令逻辑，未来 CLI/bot 共用同一执行路径。
- **R6 会话删除级联**：`SessionManager.delete` 级联清理 attachments/shells/approvals/skill_usage/scheduler tasks（各 store 新增 `deleteForSession`，bridge 注册 cleaner）。
- **R8 持久化错误可见**：`new`/`rename` 不再吞 `SessionStoreError`（传播 -> 500）；`_touchAndPersist` 检查 `save()` 返回值并告警。
- **R9 只读会话访问**：新增 `SessionManager.loadOrGet`（不改变 current session），`/compact` 与 scheduler 触发改用它，不再劫持全局 current-session 指针。
- **R10 DownloadTool 解耦**：`DownloadTool` 改依赖核心层 `DownloadSink` 协议（不再 import gateway `DownloadRegistry`）。
- **R12 共享原子 JSON 持久化**：`agent.persistence.atomicWriteJson`（temp+`os.replace`）应用于 SessionStore/SchedulerStore/ApprovalStore/MemoryStore/AttachmentIndex，崩溃不再截断/损坏。
- **R13 单一 Gateway 装配源**：`app.runtime.buildGatewayApp` 统一两个入口（webserver/desktop）的依赖装配，删除会分裂状态所有权的 try/except fallback。
- **R14 shell 重启恢复**：`ShellManager.get` 懒恢复（从 `cwd`/`env.sh` 重建 ShellState），重启后 `run_command` 直接可用、保留 env；`new_shell` 仍按 §8.3 重置。
- **R7 调度器状态+历史（§7.3）**：`SchedulerTask` 增 `status`（waiting/running/completed/failed/disabled）；`SchedulerRunStore`（每任务 JSONL）记录每次执行；`_handleTrigger` 更新状态+追加历史；`deleteTask` 级联清理历史。
- **主题对比度修复**：`--paper` 此前同时充当「强调文字」与「卡片底色」，编辑器主题下为暗底色 -> 文字隐形。拆分为 `--card`（卡片底）+ `--paper`（亮文字）；并修 Atelier 同样问题、链接色（`--petrol-2`->`--petrol`）、过暗的 `--muted-2`。WCAG 审计全 11 主题达标。

### 延后：R11 ShellRunner 平台抽象
`RunCommandTool`/`ShellManager` 硬编码 bash（`subprocess.run(['bash','-c',…])` + env.sh/cwd 语义）。审计建议抽象 `ShellRunner` 协议 + `BashShellRunner` 实现以支持 Windows。**延后理由**：目标平台为 Linux/WSL/macOS（README §0.2），均内置 bash；Windows 非当前目标。该重构侵入 shell 工具核心（subprocess/状态语义迁移），收益（Windows 可移植性）不在当前需求内，风险高于收益。未来若需 Windows 支持再引入 `ShellRunner` 协议。


---

## 第 2 轮架构审计（9 项）

在 14 项第一轮整改完成后，对变更后的代码库做了 4 方向（变更回归/解耦/重复代码/README 合规）第二轮审计，发现 11 项新问题，按价值排序整改。本轮已完成 7 项、延后 4 项。~7 个提交、181 tests 通过。

- **R1 移除单例共享可变状态（并发）**：`ToolExecutor._session_id` 与 `ContextBuilder._selected_skill_name` 是进程级单例，无同步。调度器线程+Gateway 线程+多标签并发时，session B 的 `_prepare` 覆盖 `tool_executor._session_id` 为 B -> session A 的工具执行注入 session_id=B -> 解析到错误 workspace/attachment。修复：移除 `ToolExecutor._session_id`/`setSessionId`，agent loop 改为每次调用设置 `tc.session_id = session_id`（per-call，无共享状态）；` selected_skill` 移至 `Session` 对象（瞬态、不持久化），`ContextBuilder.build()` 从 session 读取。每个 `run()`/`runStream()` 自包含，不再依赖单例状态。
- **R2 select_skill 成功路径缺失 tool_result**：模型自动选择 skill 时 `_handleSelectSkill` 成功路径不追加 `ToolResultMessage`（仅 not-found 分支有）。LLM API 拒绝「tool_calls 无跟随 tool_result」 -> turn 中断 -> §9.3 自动 skill 完全不可用。修复：始终追加 `ToolResultMessage`（成功：`Skill 'X' loaded`，失败：`Skill not found`），使每个 tool_call 在下一轮 LLM turn 前都有对应的 tool_result。
- **R3 审批无人值守模式阻塞**：调度器（`on_event=None`）+ 非流式 `/chat` 调用 `waitForDecision` 阻塞 300s 且无法审批（无 SSE 流，/chat 同步运行于事件循环 -> 网关冻结）。修复：无人值守模式（`on_event=None` + 非交互）立即拒绝，不阻塞；Web 流式（`on_event` 真值）仍阻塞+emit ApprovalRequiredEvent。
- **R4 ConfigRouter 非原子写**：`_writeJson` 与 `.md` 写入掉队于第一轮原子化迁移（未用 `atomicWriteJson`/新增 `atomicWriteText`），崩溃中的 `PUT /config` 会截断 `models.json`/`runtime.json` -> 重启垮进程。修复：ConfigRouter 改用共享 `atomicWriteJson`/`atomicWriteText`。
- **R8 gateway->bridge 反向依赖**：`CommandRouter` 顶层 `from app.runtime.commands.CommandRegistry import CommandRegistry`（gateway import bridge，方向错误）。修复：移入 `TYPE_CHECKING`（已有 `from __future__ import annotations`，运行时不受影响）。
- **R11 上下文质量**：`_runLoop` 在 tool_calls 存在时同时追加 `AssistantMessage` 与 `ToolCallMessage`（携带相同文本）-> 上下文重复。修复：仅最终回合（无 tool_calls）追加 `AssistantMessage`；有 tool_calls 时由 `ToolCallMessage` 携带文本。
- **R7 GET /sessions/{id} 不应改变当前 session**：`SessionRouter.getSession` 调用 `switch()`（副作用），GET 应只读。修复：改用 `loadOrGet`（与第一轮 R9 一致）。
- **R9 读取路径统一**：4 个 store 各自内联 `json.loads(path.read_text())` 而 `agent.persistence.readJsonFile` 从未被调用。修复：全部改用 `readJsonFile(path)`，与原子写路径对称。
- **R6 调度器生命周期竞争**：`_handleTrigger` 的 `finally` 无条件回存 task；若会话在触发中被删除（级联 `deleteForSession`），回存会在磁盘上复活已删除的任务（僵尸任务）。修复：存前检查 `self._store.load(task.task_id) is not None`；执行记录（runs）仍追加。

### 延后（第 2 轮）

- **R5 序列化分化/漂移**：`BaseMessage.toDict`、`SessionRouter.serializeMessage`、`GatewayServer._serializeEvent`三套独立序列化同一逻辑概念（字段集、类型名不一致）。延后：需统一消息序列化协议（toUiDict/shared field defs），跨层改动较多、收益（一致性）低于风险。
- **R6b 全局指针残留**：`AgentRuntime._prepare` 仍调用 `session_manager.switch()`，若两个并发入口同时 run 会互相复写 `_current_session_id`。延后：`switch` 改为 `loadOrGet` 需审查 run 内依赖 `_current_session_id` 的调用方（`ChatService.send` 无 session_id 时用 `current()`），改动收关 session 切换语义，风险中等。
- **R10 测试隔离/可重定位性**：8 个存储层硬编码 `Path('data/<subdir>')` 模块常量，测试靠 `os.chdir` 隔离。延后：改为可注入 root dir 参数，测试用 temp dir，无需 chdir。


---

## 继续迭代（R6b 遗留指针 + R10 测试隔离 + ChatService 清理）

- **R6b AgentRuntime._prepare 不再修改全局 current-session 指针**：`_prepare` 此前调用 `switch()` 设置 `_current_session_id`——调度器触发 session B 时会覆盖 session A 的「当前」指针（最后一个共享单例状态，ToolExecutor 与 ContextBuilder 已在 R1 修复）。改为 `loadOrGet`（只读）。`SessionRouter.updateSession` 同步改为 `loadOrGet(session_id)`（返回刚改名的 session，而非碰巧是当前的 session）。
- **删除死代码 ChatService**：`ChatService.send/.sendStream/.sendWithSkill` 零调用方（CLI 已遗弃），其 `current()` 调用因 `_prepare` 不再设置 `_current_session_id` 而不可靠。移除文件、bridge 导入/全局/构造/getter；`IntentExecutor` 的最后一处 `switch()` 改为 `loadOrGet`。全项目零 `switch()` 调用在 SessionManager 外、零 `current()` 消费方。
- **R10 测试隔离（store root param）**：SessionStore/SchedulerStore/ApprovalStore/MemoryStore 每个都有硬编码的 `Path('data/<subdir>')` 模块常量；测试靠 `os.chdir` 隔离。改为可选 `root: Path | None` 构造参数（默认回退到常量），添加 `_dir` 属性。测试现在可传 `tmp_path` 而非 chdir。
- 最终状态：agent-core 零 gateway 导入；gateway→runtime 仅导入核心协议（`DirectoryLister`、`CommandRegistry` 在 TYPE_CHECKING 下）；前端零 FS/命令逻辑；181 tests。
- 余下延后项：R5 序列化（`BaseMessage.toDict`/`serializeMessage`/`_serializeEvent` 三套独立序列化服务持久化/REST/SSE 不同协议——属协议分异，非简单重复）；ShellRunner（Linux/WSL/macOS 目标均内置 bash，Windows 非当前目标）。两项均附设计理由。


- **R5 序列化单一源头**：`serializeMessage` 此前与 `BaseMessage.toDict()` 独立定义每种消息类型的字段——两套字段定义相互漂移。改为从 `msg.toDict()` 派生 UI 字典（`_type`→`type` 换名），持久化 schema 是字段定义的唯一真相源。输出格式不变（5 种消息类型逐比特验证）；移除了 SessionRouter 上不再需要的 4 个消息子类导入。

## 最终状态

- **2 轮对抗式审计**，25 项发现，**24 项已解决**，~30 个提交，181 tests 全通过。
- **延后 1 项**：ShellRunner 平台抽象（`RunCommandTool` 硬编码 bash）。延后理由：目标平台 Linux/WSL/macOS（README §0.2）均内置 bash；Windows 非当前目标。该重构侵入 shell 工具核心，收益不在当前需求内。
- **架构约束全通过**：agent-core 零 gateway 导入、零共享单例状态、零 switch() 位于 SessionManager 外；gateway→runtime 仅导入核心协议（TYPE_CHECKING）；frontend 零 FS/命令逻辑。
- 工作树干净。

---

## 后继 Agent 交接（Handoff）

### 环境
- Python 3.10+，venv 在 `/home/zhj/Projects/sjtu-agent/.venv`。
- 运行测试：`python3 -m unittest tests.test_<module>`（181 tests，全部在 `tests/` 下）。
- Babel 前端转译校验：`node -e '...'`（`@babel/standalone` 安装在 `/tmp/node_modules/`）。
- WebServer 启动：`python -m app.webserver`（端口 8000）；desktop：`python app/webgui/DesktopApp.py`。
- 工作目录：`/home/zhj/Projects/sjtuclaw`。

### 当前架构核心约束
1. **agent-core（`agent/`）不得导入 gateway**：agent 核心只依赖自身协议（`DirectoryLister`, `AttachmentService`, `FileReader`, `DownloadSink`）。具体 gateway 实现由 bridge（`app/runtime/__init__.py`）注入。
2. **gateway→runtime 仅在一级方向**：gateway 可导入 runtime 核心模块（如 `app.runtime.commands.`），但 `app.runtime.__init__`（bridge 组合根）只应被 gateway 视作组装点。建议把「gateway→bridge」放在 `TYPE_CHECKING` 下。
3. **无共享单例状态**：`ToolExecutor._session_id` 已移除；`ContextBuilder._selected_skill_name` 移至 `Session.selected_skill`；`AgentRuntime._prepare` 使用 `loadOrGet` 而非 `switch`。不要往单例上挂请求级状态。
4. **持久化全部原子化**：所有 store 使用 `agent.persistence.atomicWriteJson`（temp+`os.replace`）；文本文件使用 `atomicWriteText`。ConfigRouter 也已统一。
5. **路径补全**：`DirectoryLister.listEntries(path) -> list[(name, is_dir)]`；`PathCompleter(lister, home, cwd, dirs_only=True)`——`dirs_only=False` 给 `/file` 用。
6. **附件**：统一模型 `Attachment`（`agent/attachments/`），含 `source`/`original_path`；`createAttachment` 是唯一漏斗；`ContextBuilder` 一次性注入到 conversation（`presented_attachment_ids` 去重）；`read_attachment` 工具无 workspace/无审批。
7. **审批**：流式 web 模式有 `ApprovalRequiredEvent` + 阻塞等待；无人值守（`on_event=None`）快速失败。审批由 `safety_level` 驱动（不再维护白名单）。
8. **slash 命令**：全部经 Runtime `CommandRegistry`；前端无命令逻辑；`/session list|switch|rename|delete` 由 `IntentExecutor` 服务端履行。

### 唯一延后项
- **ShellRunner 平台抽象**：`RunCommandTool`/`ShellManager` 硬编码 bash（`subprocess.run(['bash','-c',…])` + env.sh/cwd 语义）。如果未来需要 Windows 支持，抽象 `ShellRunner` 协议 + `BashShellRunner` 实现，替换 core 中的 subprocess/bash 调用。

### 最近提交（squashed）
- `6d1b164`：2-round 对抗式架构审计整改（24/25 findings，181 tests），详见 progress.md 上半部分。
- `544253e`：统一文件输入（`/file` + Attachment）。
- `b8b1d77`：Runtime 斜杠命令框架 + 编辑器主题包。

---
## 后续前端 UI 改进

### 1. Workspace 路径自动补全（commit c03546c）

**完成时间**: 2026-07-10

#### 所做工作
- **后端**：`gateway/WorkspaceRouter.py` 新增 `GET /workspace/list?prefix=` 端点，使用 `LocalDirectoryLister` 列出匹配的子目录（仅目录），支持 `~` 展开、绝对路径、前缀过滤，返回 `{name, path}`。
- **前端**：`WorkspaceDialog` 新增 debounced completion（150ms 防抖），输入时自动请求 `/workspace/list`；弹出窗口（`.ws-complete`）显示匹配目录；键盘导航（↑↓/Tab 选中/Escape 关闭）、鼠标点击选中；选中后自动触发 `/workspace/validate` 校验。
- **CSS**：新增 `.ws-complete`、`.ws-comp-item`、`.ws-comp-path` 样式，含滚动条、hover/active 状态。

#### 验证
- 端点测试：`~/Proj` → `Projects/`、`~/.c` → `.cache/ .cargo/ .claude/` 等、`/` → 根目录全部子目录、空 prefix → 空列表。
- 全量 73 测试（test_intent_executor、test_path_completion 等）通过。

#### 新增/修改文件
- `gateway/WorkspaceRouter.py`（新增 `/list` 端点）
- `app/webgui/index.html`（WorkspaceDialog 完成窗口 + 样式）

---
### 2. OpenClaw SVG 图标 + Favicon（commit 74a7778）

**完成时间**: 2026-07-10

#### 所做工作
- 记录 `app/webserver/openclaw.svg` 到 Git（龙虾造型渐变色 SVG 图标）。
- **Favicon**：`<link rel="icon">` 用 base64 内联 SVG data URI，所有浏览器直接显示图标。
- **品牌标识**：侧边栏左上角原来 CSS `::before` 伪元素渲染的 `◢◤` 字符，替换为真实 inline SVG（16×16px），保留文字 `SJTU`。

#### 验证
- `GET /` 返回页面，浏览器标签页显示龙虾图标；侧边栏品牌区正常渲染 SVG + 文字。
- 73 测试通过。

#### 新增/修改文件
- `app/webserver/openclaw.svg`（记录到 Git）
- `app/webgui/index.html`（favicon + 内联 SVG + CSS）

---
### 3. 品牌合并为 SJTUClaw（commit d429c32）

**完成时间**: 2026-07-10

#### 所做工作
- 侧边栏品牌文字 `SJTU` + `Claw` 合并为统一的 `SJTUClaw`；移除废弃的 `.brand-name` span 和 CSS。
- 字体改为 IBM Plex Sans 17px、颜色统一使用 `var(--petrol)`（所有主题下均为主题色）。
- SVG 图标略增至 18×18px 保持视觉平衡。

#### 验证
- 73 测试通过。

#### 修改文件
- `app/webgui/index.html`（移除 `.brand-name`、合并 span、调整 CSS）

---
### 4. 命令弹出窗口 PgDn/PgUp 滚动（commit 038aa62）

**完成时间**: 2026-07-10

#### 所做工作
- **PgDn**：将命令弹出窗口（`CommandPopup`）内容向下滚动一屏高度（`scrollTop += clientHeight`）。当滚动容器已在底部时（`scrollTop ≥ scrollHeight - clientHeight`），将高亮移至最后一项。
- **PgUp**：向上滚动一屏。当已在顶部时（`scrollTop ≤ 0`），将高亮移至第一项。
- 新增 `cmdPopupRef`（`useRef`），通过 `popupRef` prop 传入 `CommandPopup`，使 `onKey` 处理器能直接操纵滚动容器的 `scrollTop`/`scrollHeight`/`clientHeight`。

#### 验证
- 逻辑正确：`scrollHeight === clientHeight`（不溢出时）PgDn 直接选中末项；有滚动时先滚动、到底后选中末项。
- 服务器 200，Babel 转译无报错，73 测试通过。

#### 修改文件
- `app/webgui/index.html`（`CommandPopup` ref prop + `onKey` PgDn/PgUp 分支）

---
### 注意事项
- 以上均为纯前端 UI 改进，不影响 Runtime 核心架构约束。
- 无新增 Python 包依赖。
- 所有修改已通过 `python -m unittest` 验证。

---

## 附件可见性与模型读取修复（2026-07-10）

### 背景
用户反馈两个症状：
1. 重新加载网页后，输入框上方的附件 chip 保留，但**对话中**的附件记录消失。
2. 让 AI 总结附件（如"总结 main.cpp"）时，模型调用 `search_file`/`list_dir` 而非直接读取附件。

### 诊断结论
`/file` 与网页上传的**持久化与核心机制本身工作正常**（25/28 单测通过；`data/sessions/<sid>/attachments/` 有真实字节 + `index.json`；HTTP 端到端上传 + `/file` 落盘并跨重启重载成功）。问题在**可见性**与**模型行为**：

- **症状1根因**：附件呈现以 `SystemMessage` 持久化进 `session.conversation`（`ContextBuilder.presentNewAttachments`，原在 `build` 内），`SessionStore` 保存所有消息含 system，GET `/sessions/{id}` 以 `type:"system"` 返回；但前端 `Step` 组件对 `system` 类型 `return null` 不渲染。"📎 Uploaded" 气泡又是纯前端临时态，不持久化。
- **症状2根因**：① `system_prompt.md`/`soul.md` 完全没提附件/`read_attachment`；② `>12KB` 或非文本文件只给元数据，且呈现文本里没写"用 read_attachment"（只在 docstring）；③ once-only 呈现会跌出 recent 窗口后不再注入，模型彻底丢失附件认知；④ 附件呈现落在用户消息**之后**（`_prepare` 先加用户消息再 `build`）。

### 所做工作
- **`agent/context/ContextBuilder.py`**：
  - 抽出 `presentNewAttachments(session)` 方法（once-only 呈现，单一职责不变），`build()` 不再负责呈现。
  - `_attachmentPresentation`：非内联（过大/二进制/内容缺失）分支追加 `内容未内联。读取此文件请调用 read_attachment 工具，参数 attachment_id=<id>。`
  - `build()`：memory 之后注入**常驻 ephemeral `[Attachments]` 清单**（每附件一行元数据 + `调用 read_attachment(attachment_id=<id>) 读取内容`），不写进 `session.conversation`、不参与 once-only、不受 recent 窗口限制、不扰动 `compacted_up_to`。
- **`agent/runtime/AgentRuntime.py`**：`_prepare` 在 `addMessage(UserMessage)` **之前**调 `presentNewAttachments`，使呈现按时间顺序落在用户消息之前（run/runStream 共享，两条路径都覆盖）。
- **`config/system_prompt.md`**：新增"附件"段落，告知模型 `[Attachment id=...]` 块/`[Attachments]` 清单的含义、内联 vs `read_attachment` 的取舍，并明确**对已附加文件优先 `read_attachment` 而非 `search_file`/`list_dir`**。
- **`app/webgui/index.html`**：`Step` 组件新增 `type==="system"` 分支——仅渲染 `content` 以 `[Attachment id=` 开头的消息为附件记录卡片（📎 filename · size · mime · source），其余 system 消息仍 `return null`；新增 `.attach-record`/`.attach-record-name`/`.attach-record-meta` 样式。

### 验证
- `python -m unittest tests.test_file_attachment`：28 测试全过（25 原有 + 3 新增：`test_manifest_always_present_and_lists_ids`、`test_manifest_absent_when_no_attachments`、`test_presentation_precedes_user_message`；并更新 `ContextBuilderAttachmentTest` 改用 `presentNewAttachments`）。
- `python -m unittest discover tests`：184 测试全过，无回归。
- 端到端探针：呈现先于用户消息（索引 [5,6] < 用户 7）；清单含双 id + read_attachment 提示；大文件(>12KB)=元数据+提示非内联，小文件=内联；持久化 `_types=['system','system','user']`（呈现在用户消息前，跨重载保留）。
- 前端 regex 对三种头格式（含/不含 path、二进制 mime）解析正确；`[Memory]` 等 system 消息被 guard 跳过；GET / 返回 200。

### 修改文件
- `agent/context/ContextBuilder.py`、`agent/runtime/AgentRuntime.py`、`config/system_prompt.md`、`app/webgui/index.html`、`tests/test_file_attachment.py`
- 新增文档：`doc/architecture-step-attachments-visibility.md`、`doc/api-reference-step-attachments-visibility.md`

### 注意事项
- 未改动 `AttachmentRouter`/`AttachmentStore`/`AttachmentIndex`/`FileCommands`/`LocalFileReader`/`SessionStore`/`read_attachment` 工具——持久化与路由本就正确。
- `presentNewAttachments` 是从 `build` 抽出的纯重构 + 调用点前移，呈现在对话中的语义不变（仍 once-only、仍参与压缩），仅顺序修正为先于用户消息。
- 常驻 `[Attachments]` 清单是 ephemeral（每轮重建、不入对话、不持久化），体积有界（每附件一行元数据）。

---

## Approval 完善 Phase 1：README 合规修复（2026-07-11）

### 背景
对照 Claude Code / Codex 的 approval 模型与 README §8.5/§8.6/§9.4 的硬性要求，审查现有 approval 实现后发现三处不合规与体验缺口。Phase 1 只做**合规修复**（模式/allowlist/diff 预览等留待后续 Phase）。

### 诊断结论（三处必改）
1. **拒绝原因被丢弃（违反 §8.5）**：WebGUI reject 硬编码 `{reason:"rejected by user"}`；`_executeWithApproval` 返回 `result=f"Approval {status} for {tool}"` 也不含 reason。模型看不到用户拒绝理由，无法被「指导继续回答」。
2. **CLI 审批是死代码（违反 §8.6）**：`ApprovalManager.interactive` 默认 `True`，但唯一入口 `buildRuntime()` 把它设为 `False`；`createApproval` 里的 `input("Approve? [y/N]")` 分支没有任何入口触发。即「CLI 也能审批」未实现。
3. **skill 自主使用无 approval（违反 §9.4）**：`select_skill` 被 special-case 直接调用 `_handleSelectSkill` 加载 skill，完全跳过 approval 门。§9.4 要求「模型自主决定使用 skill 之前必须向用户发送一个 approval 信息」。

### 所做工作
- **拒绝原因端到端（§8.5）**：
  - `agent/runtime/AgentRuntime.py` `_executeWithApproval`：reject/expired/missing 分支的 `ToolResult.result` 追加 `approval.reason`（如 `Approval rejected for run_command: don't touch prod config`），使理由进入 session 历史、后续 LLM 可见。
  - `app/webgui/index.html`：Reject 改为两步--点击 Reject 展开内联 `ab-reason` 输入框（占位「Why reject? (shown to claw)」），Enter 确认 / Esc 取消，Confirm 提交真实 reason；空 reason 回退为 `"rejected by user"`。新增 `rejecting`/`rejectDraft` 状态与 `.ab-reject-form`/`.ab-reason`/`.ab-confirm-reject`/`.ab-cancel` 样式。`resolveApproval(decision, reason)` 把 reason 写入 reject body。
- **CLI 交互审批（§8.6）**：
  - `app/runtime/__init__.py` `buildRuntime(interactive: bool = False)`：新增参数，`_approval_manager.interactive = interactive`。Web/Gateway 入口不变（默认 False）；CLI 传 True。
  - `app/cli/`（新包，`__init__.py`/`__main__.py`/`main.py`）：最小 stdlib REPL。`--workspace/-w`（缺失则启动时提示，因 `SessionManager.new` 要求已存在目录）；`/workspace <path>` 切工作区（开新 session）、`/new`、`/exit`；其余行 `runtime.run(session_id, line)`。run() 在 interactive 模式下经 `createApproval` 的 `input()` 同步审批写/shell 工具与自主 skill。
  - `agent/approval/ApprovalManager.py`：interactive 分支升级--`_approvalPrompt(tool_name, arguments)` 按工具生成可读摘要（`run_command` 显示命令、`select_skill` 显示 skill 名+reason、文件工具显示路径等）；reject 时再 `input("Reason (optional, shown to claw): ")` 收集原因，空则回退 `"rejected by user"`。
- **自主 skill 使用阻塞审批（§9.4）**：
  - `agent/runtime/AgentRuntime.py`：新增 `_gateSkillUse(session, tc, conversation, on_event)` + `_skillDenied(tc, conversation, reason)`。agent loop 中 `select_skill` 不再直接 `_handleSelectSkill`，而是先 `createApproval(tool_name="select_skill")`，复用与 `_executeWithApproval` 相同的决策流：CLI 同步 `input()`；Web 发 `ApprovalRequiredEvent` + `waitForDecision` 阻塞；unattended（无 `on_event`，如 scheduler/非流式 run）直接 deny。批准 -> `markExecuted` + `_handleSelectSkill` 加载；拒绝/过期/unattended -> 不加载，追加 `ToolResultMessage(is_error=True)` 含原因。**仅作用于模型自主 `select_skill`**；用户显式 `skill_name`（`_prepare` 中 `source="explicit"`）不经此门（用户已自选）。
  - `app/webgui/index.html`：approval banner 对 `select_skill` 显示 `Skill '<name>'` + reason，而非裸工具名，使 §9.4 的「让用户知道 claw 使用了 skill」可读。

### 验证
- 新增测试 10 个，全过：
  - `tests/test_approval_gate.py` 增 `test_reject_reason_surfaces_in_result`（reason 进入 ToolResult）。
  - `tests/test_skill_approval.py`（新）：批准加载+markExecuted、拒绝不加载+reason 入 tool_result、unattended 阻断。
  - `tests/test_cli_approval.py`（新）：interactive 批准、reject 收集 reason、空 reason 回退、prompt 显示命令/skill 名（monkeypatch `builtins.input`）。
- `python -m unittest discover tests`：**192 测试全过**，无回归。
- CLI 冒烟：`python -m app.cli --help` 正常；无 workspace 时提示并干净退出。
- WebGUI JSX 结构校验：花括号/圆括号平衡 diff=0（方括号 -1 为既有，本次偏移 0）。

### 修改文件
- `agent/runtime/AgentRuntime.py`、`agent/approval/ApprovalManager.py`、`app/runtime/__init__.py`、`app/webgui/index.html`
- 新增：`app/cli/__init__.py`、`app/cli/__main__.py`、`app/cli/main.py`、`tests/test_skill_approval.py`、`tests/test_cli_approval.py`
- 新增文档：`doc/architecture-approval-phase1.md`、`doc/api-reference-approval-phase1.md`

### 注意事项
- Phase 1 只做合规；**未**引入审批模式（ask/accept_edits/plan/auto）、allowlist/"always allow"、diff 预览、沙箱--这些是后续 Phase。
- scheduler（`SchedulerManager.run` 非流式）属 unattended：写/shell 仍 fail-fast，自主 skill 现也被阻断（无用户可通知，符合 §9.4）。这是预期行为；后续 Phase 的 allowlist/模式可让受信命令在 unattended 下放行。
- CLI 是最小 REPL，非 `prompts/cli.md` 中的完整 Textual TUI（独立大任务）。
- `Session.workspace_path` 不可变，故 `/workspace` 通过开新 session 实现，而非原地改工作区。

---

## Approval 完善 Phase 2：审批模式 + allow/deny 规则（2026-07-11）

### 背景
Phase 1 修了 README 合规缺口。Phase 2 借鉴 Claude Code（default/acceptEdits/plan/bypassPermissions + allow/deny 规则）与 Codex（suggest/auto-edit/full-auto），引入**审批模式**与**allow/deny 规则**，消除「每条 `npm test` 都问」的弹窗疲劳，并让 unattended（scheduler）能凭受信规则放行写操作。

### 所做工作
- **新增 `agent/approval/PermissionsConfig.py`**：`Rule` / `PermissionsConfig` 数据类 + `loadPermissionsConfig` / `savePermissionsConfig`。`config/permissions.json` **可选**：缺失→默认（mode=ask、空规则、timeout 300）；存在但格式错→抛 `PermissionsConfigError`（CLAUDE.md 配置纪律：存在的文件不静默回退）。提交了示例 `config/permissions.json`（mode=ask、空规则）。
- **四种模式**（`MODE_ASK/ACCEPT_EDITS/PLAN/AUTO`）：
  - `ask`（默认）：每个 write/shell 询问。
  - `accept_edits`：write 自动批准，shell 仍询问。
  - `plan`：write/shell 一律自动拒绝（只读模式）。
  - `auto`：全部自动批准（危险，无沙箱）。
- **allow/deny 规则**：`{tool, pattern, scope}`，`pattern` 为 glob，按工具「签名字符串」匹配（`run_command`→command、文件工具→path、`copy_attachment_to_workspace`→target_path、`new_shell`→cwd、`select_skill`→skill_name）。`scope`：`persistent`（写回 `config/permissions.json`）/`session`（内存，重启清）。`fnmatch.fnmatchcase` 大小写敏感匹配。
- **`ApprovalManager` 重构**：
  - `__init__(timeout_seconds=300, permissions_config=None, config_path=...)` 接受配置。
  - `permission_mode` / `setPermissionMode(mode)`（运行时可改，会话级覆盖、**不持久化**）。
  - `addAllowRule/addDenyRule`、`matchRule`、`_signature`、`permissionsSnapshot`。
  - **`decide(session_id, tool_call_id, tool_name, arguments, safety) -> ApprovalRequest`**：Phase 2 新入口。决策顺序（安全优先）：deny 规则 → plan → auto → allow 规则 → accept_edits(write) → 交 `createApproval`（CLI inline 提示 / Web pending）。自动决策的请求直接以 approved/rejected 返回，不弹窗。
  - `ApprovalRequest` 新增 `resolved_by`（`""`/`user`/`auto:rule`/`auto:mode`/`plan`/`deny`/`timeout`），`toDict/fromDict` 向后兼容。`approve/reject/createApproval/expireDue` 设置对应 `resolved_by`。
- **`AgentRuntime`**：`_executeWithApproval` 与 `_gateSkillUse` 改用 `decide()`。自动批准→执行 + 发 `ApprovalAutoApprovedEvent`（透明）；自动拒绝（plan/deny）→返回含原因的 `ToolResult`；pending→既有 CLI/Web/unattended 流程。`select_skill` 传 `safety=shell`，故 `accept_edits` **不**自动批准 skill 使用（它不是文件编辑）。
  - **副作用收益**：scheduler（unattended）现在能凭 allow 规则 / auto 模式放行写操作（Phase 1 的 fail-fast 只作用于 needs-prompt 的 pending 请求）。
- **Gateway**：`ApprovalRouter` 新增 `POST /approvals/rules`（加 allow/deny 规则）；新 `createPermissionsRouter` 提供 `GET /permissions`（读 mode+规则）、`PUT /permissions/mode`（切模式）。`GatewayServer` 挂载两者 + 序列化 `ApprovalAutoApprovedEvent` 为 SSE `approval_auto_approved`。
- **`app/runtime/__init__.py`**：`buildRuntime` 调 `loadPermissionsConfig()` 注入 `ApprovalManager`。
- **WebGUI**：topbar 增模式 `<select>`（ask/accept_edits/plan/auto，`PUT /permissions/mode`）；approval banner 增「Always allow」按钮（按签名加 persistent allow 规则再批准，仅当签名非空时显示）；`approval_auto_approved` SSE 事件→绿色 `toast-ok` 提示（如 `✓ Auto-approved run_command - auto-approved (rule: git status)`）。新增 `signatureFor`/`loadPermissions`/`changeMode`/`alwaysAllow`/`showNotice` 辅助与 `.perm-mode`/`.toast-ok`/`.ab-always` 样式。

### 验证
- 新增测试 15 个，全过：
  - `tests/test_permission_modes.py`（8）：ask/accept_edits/plan/auto 各路径、deny 优先于 auto、非法 mode 报错、snapshot。
  - `tests/test_allow_rules.py`（7）：精确/glob 匹配、deny 胜 allow+auto、按工具签名、persistent 写盘+重载、session 不持久化、非法规则报错、snapshot 含 session 规则。
- `python -m unittest discover tests`：**207 测试全过**（192 + 15），无回归。
- Gateway 端点冒烟（TestClient）：`GET /permissions` 返回 mode+规则；`PUT /permissions/mode` 切换 / 非法 mode 400；`POST /approvals/rules` 加规则 / 非法 kind 400；snapshot 反映 session 规则。
- WebGUI JSX 结构校验：花括号/圆括号平衡 diff=0；新标识符全部接线（23 处引用）。

### 修改文件
- `agent/approval/PermissionsConfig.py`（新）、`agent/approval/ApprovalRequest.py`、`agent/approval/ApprovalManager.py`、`agent/runtime/StreamEvents.py`、`agent/runtime/AgentRuntime.py`、`gateway/ApprovalRouter.py`、`gateway/GatewayServer.py`、`app/runtime/__init__.py`、`app/webgui/index.html`、`config/permissions.json`（新）
- 新增测试：`tests/test_permission_modes.py`、`tests/test_allow_rules.py`
- 新增文档：`doc/architecture-approval-phase2.md`、`doc/api-reference-approval-phase2.md`

### 注意事项
- **模式为进程级（全局）**，非 per-session：多 session 共享。UI 切换是会话级覆盖、不写回 config（重启回到 config 的 mode）。per-session 模式留作后续细化。
- **session 规则实为进程级内存**（重启清，不绑特定 session）。「scope=session」语义=运行期内存、不持久化；真正按 session 生命周期清理留作后续。
- `auto` 模式**无沙箱**（SJTUClaw 未实现 Codex 的 landlock/seatbelt）；Phase 4 才考虑沙箱。当前 `auto` = 自担风险，建议仅配合 workspace 边界使用。
- 「Always allow」按**精确签名**生成规则（如 `git status` 而非 `git *`）；通配规则需手编 config。Phase 3 的 rich card 可提供规则编辑。
- deny 规则优先于一切（含 auto 模式），作为安全兜底。

---

## Approval 完善 Phase 3：体验与透明度（2026-07-11）

### 背景
Phase 2 给了模式与规则。Phase 3 补**体验与透明度**三块：丰富审批卡片（diff/命令预览/风险提示）、审批历史面板、超时倒计时。原方案这三块「纯前端」，本实现把**风险提示逻辑放后端**（`RiskHint`），使其可单测且前后端一致。

### 所做工作
- **风险提示（后端，可测）**：新增 `agent/approval/RiskHint.py` 的 `riskHint(tool_name, arguments) -> str`。`run_command` 检测 `rm -r*/rm*glob`、`sudo`、`curl|sh`、`mkfs`、`dd of=`、`chmod`、重定向到绝对路径；`overwrite_file` 提示「overwrites an existing file」；其余工具返回 `""`。**仅建议性**，不阻断、不替决策（决策仍归模式+deny 规则）。
- **事件透传**：`ApprovalRequiredEvent` 增 `risk_hint` 字段；`AgentRuntime._executeWithApproval`/`_gateSkillUse` 在 emit 时计算 `riskHint(...)` 填入；`GatewayServer` SSE 序列化为 `risk_hint`。
- **快照暴露超时**：`ApprovalManager.permissionsSnapshot()` 增 `timeout_seconds`，供前端倒计时。
- **丰富审批卡片（前端）**：新增 `ApprovalDetails` 组件替换原 `JSON.stringify(arguments)`：
  - `run_command`：命令代码块 + cwd + 风险提示（红色 `ad-risk`）。
  - `create_file`/`overwrite_file`：路径 + 内容 `<pre>`（截断 15 行）。
  - `edit_file`：路径 + old->new diff（`-` 红 / `+` 绿）。
  - `copy_attachment_to_workspace`：attachment + target_path。
  - `new_shell`/`select_skill`：摘要。
  - 兜底：`JSON.stringify`。
  - `truncateLines` 辅助。banner 改 `align-items:flex-start`、`max-width:640px` 容纳预览。
- **审批历史面板（前端）**：topbar 增「Approvals」按钮 -> 右侧 slide-over，列 `GET /approvals` 全部审批（按时间倒序）：tool、status（着色：approved/executed=petrol、rejected/expired=ember、pending=muted）、`fmtTime(created_at)`、`resolved_by`、`reason`。打开时刷新 + ↻ 刷新按钮。
- **超时倒计时（前端）**：`pendingApproval` 出现时 `useEffect` 从 `permTimeout`（`/permissions` 取）倒数；banner 显示 `⏱ {n}s`；到 0 清 banner + `showNotice("Approval timed out - claw was told it expired.")`。消除 Phase 1/2「过期后 banner 仍悬停」的陈旧态。

### 验证
- 新增测试 10 个，全过：`tests/test_risk_hint.py`（递归删除/sudo/远程脚本/mkfs/dd/chmod/绝对重定向/安全命令/空/overwrite/非命令工具）。`test_permission_modes.test_permissions_snapshot` 增 `timeout_seconds` 断言。
- `python -m unittest discover tests`：**217 测试全过**（207 + 10），无回归。
- 后端冒烟：`riskHint` 各类别返回正确；`permissionsSnapshot()["timeout_seconds"]==300`；`ApprovalRequiredEvent.risk_hint` 可设。
- WebGUI JSX 结构校验：花括号/圆括号平衡 diff=0；Phase 3 标识符全部接线（ApprovalDetails/truncateLines/fmtTime/permTimeout/approvalCountdown/showHistory/openHistory/risk_hint 等均 ≥2 处引用）。

### 修改文件
- `agent/approval/RiskHint.py`（新）、`agent/approval/ApprovalManager.py`、`agent/runtime/StreamEvents.py`、`agent/runtime/AgentRuntime.py`、`gateway/GatewayServer.py`、`app/webgui/index.html`
- 新增测试：`tests/test_risk_hint.py`；改 `tests/test_permission_modes.py`
- 新增文档：`doc/architecture-approval-phase3.md`、`doc/api-reference-approval-phase3.md`

### 注意事项
- 风险提示**仅建议性**：不阻断、不自动决策，也不写入 `resolved_by`/历史 reason；仅显示在审批卡片。真正阻断靠 Phase 2 的 deny 规则。
- 倒计时是**客户端**从 `timeout_seconds` 起 1s 步进；服务端 `expireDue` 按 `created_at` 判定过期，两者起点差一个 SSE 往返（可忽略），到 0 同步清 banner。微小漂移不影响正确性（用户点已过期的 approve/reject 也只是无操作）。
- 历史面板列**全部**审批（`listAll`，跨 session）；未分页/过滤。大量审批时未来可加分页。
- diff 预览对 `edit_file` 显示 `old_string`/`new_string` 原文（各截断 6 行），非真正的 hunk diff；足够辨识改动意图。
- Phase 3 未做 Phase 4 的沙箱。`auto` 模式仍无沙箱，deny 规则仍是安全兜底。

---

## Scheduler 接入 WebServer：Gateway /tasks + 一次性任务 + WebGUI 任务面板（2026-07-13）

### 背景
Scheduler 核心引擎（`agent/scheduler/`）此前已实现并在 `buildRuntime` 中启动，但**没有对外接口**--`getSchedulerManager()` 定义了却从未被 Gateway 调用，无法通过 HTTP 创建/列表/取消任务，WebGUI 也无任务管理 UI（README §7.5 要求「所有任务管理都通过服务端接口」）。此外 README §7.2 要求**一次性 + 周期性**两类任务，但旧模型只有 `cron_expression`，一次性任务非一等支持。

### 所做工作
- **一次性任务（§7.2）**：`SchedulerTask` 新增 `run_at: str | None`（ISO-8601 datetime）字段，`cron_expression` 改为可选；`is_one_shot` 属性；`toDict/fromDict` 含 `run_at`/`one_shot`，向后兼容（旧记录 `run_at=None`）。
- **CronScheduler 双触发器**：`run_at` -> APScheduler `DateTrigger`（一次性，触发后不再重发）；`cron_expression` -> `CronTrigger`（周期性）。新增 `nextRunTime(task_id)` 读 APScheduler `job.next_run_time`。
- **SchedulerManager**：
  - `createTask` 接受 `cron_expression` 或 `run_at`（二选一，都缺/都给报 `ValueError`）。
  - `_handleTrigger`：一次性任务触发后自动 `enabled=False`（DateTrigger 本不重发，标记 inactive）；**保留终态 status**（completed/failed）--修了 `enabled` setter 把 status 重置成 "disabled" 的坑（构造函数原本 `not enabled -> status="disabled"` 会覆盖 reload 时的终态，改为仅在 status=="waiting" 时覆盖）。
  - 新增 `getTask(task_id)`、`nextRunTime(task_id)`。
  - `__init__` 新增 `tasks_dir` 参数（测试隔离用临时目录）。
- **Gateway `/tasks` 路由**（新 `gateway/SchedulerRouter.py`）：`POST /tasks`（创建）、`GET /tasks`（列表，支持 `?session_id=` 过滤）、`GET /tasks/{id}`、`DELETE /tasks/{id}`（取消+删历史）、`POST /tasks/{id}/trigger`（手动触发）、`GET /tasks/{id}/runs`（执行历史）。列表/详情带 `next_run_at`。`createGatewayApp` 新增 `scheduler_manager` 参数并挂载；`buildGatewayApp` 传入 `getSchedulerManager()`。
- **WebGUI 任务面板**：topbar 增「Tasks」按钮 -> 右侧 slide-over。含创建表单（name/prompt/类型 cron|run_at/计划值，session 默认当前）、任务列表（类型、计划、next_run、status、session、prompt）、操作按钮（Run now / Runs / Cancel）、执行历史展开（每次 run 的 status/时间/reply/error）。复用 `.hist-*` 样式 + 新增 `.task-*`。

### 验证
- 新增测试 9 个，全过：`tests/test_scheduler_router.py`（创建 cron/one-shot、必填校验、互斥校验、非法 cron、列表+过滤、get/delete/trigger/runs、一次性触发后自动 disable 且保留 completed 状态、toDict 往返）。用临时目录隔离，不污染 `data/tasks/`。
- `tests/test_scheduler_history.py` 4 个既有测试仍过（含 `test_disabled_task_has_disabled_status`）。
- `python -m unittest discover tests`：**226 测试全过**（217 + 9），无回归。
- WebGUI JSX 结构校验：花括号/圆括号平衡 diff=0。

### 修改文件
- `agent/scheduler/SchedulerTask.py`、`agent/scheduler/CronScheduler.py`、`agent/scheduler/Scheduler.py`、`agent/scheduler/SchedulerManager.py`
- `gateway/SchedulerRouter.py`（新）、`gateway/GatewayServer.py`、`app/runtime/__init__.py`、`app/webgui/index.html`
- 新增测试：`tests/test_scheduler_router.py`

### 注意事项
- **Scheduler 仍由 webserver 进程 host**（`buildRuntime` 里 `SchedulerManager.start()`）。CLI 目前也会启动自己的 scheduler（`buildRuntime(interactive=True)`）--若 CLI 与 webserver 同时运行会双触发，是潜在问题；CLI 应改为通过 Gateway `/tasks` 管理任务、不 host scheduler（后续处理）。
- 定时任务走 `agent_runtime.run()`（unattended）：写/shell 工具按 approval 语义 fail-fast，需预先配 allow 规则或 `accept_edits`/`full` 模式才能在定时任务里执行写操作（§8.6/§9.4 unattended 语义）。
- 一次性任务触发后 `enabled=False`、status 保留终态（completed/failed），列表中可见但不再触发。
- 停机期间错过的触发**不补执行**（下次到点再触发），符合 §7.2 允许的实现者自定边界。

---

## Textual CLI 重写（app/cli，仿 Claude Code / Codex CLI）（2026-07-15）

### 背景
原 `app/cli/main.py` 是 stdlib 最小 REPL（Phase 1 审批工作的产物）。本次用 **Textual** 重写为完整 TUI，界面模仿 Claude Code / Codex CLI（单列对话 + 命令补全 + 内联工具卡片 + 审批弹窗），并支持**所有 slash command（含补全）**。设计沿用 frontend-design skill：调色板与 WebGUI 同源（petrol/ember/ink）、IBM Plex Mono、签名元素为「带 petrol 左边线的工具调用卡片」。

### 所做工作
- **`app/cli/widgets.py`**：`ConversationLog`（VerticalScroll，每条消息一个 Static：user/assistant 流式/ToolCall 卡片/ToolResult 卡片/system/error）、`AssistantBubble`（逐 delta 累积流式渲染）、`InputBar`（Input + 提示符）、`CommandPalette`（Static，实时过滤补全列表，App 用 priority binding 驱动 up/down/tab）。
- **`app/cli/app.py`**：`SjtuclawApp(App)`，内联 CSS（设计 token），compose = Header / Conversation / CommandPalette / InputBar / Footer。`runStream` 跑在 `@work(thread=True)`，事件经自定义 Message 投递到 UI 线程渲染。`on_input_changed` 经 `call_after_refresh` 刷新补全（避免 reactive 回调内重入布局）。审批经 `ApprovalModal(ModalScreen)`（y 批准 / n·Esc 拒绝），调 `ApprovalManager.approve/reject`。命令经 `CommandRegistry.dispatch` + `IntentExecutor`；`create_session`（默认 cwd）/`skill_run`（作为带 skill 的 chat）由 TUI 兜底。快捷键 Ctrl+N/L/C、F1。
- **`app/cli/__main__.py`**：`--workspace`（默认 cwd）、`buildRuntime(interactive=False)`（审批走事件而非 input()）、创建 session、运行 app。
- **设计取舍**：单列布局（仿 Claude/Codex，非 prompts/cli.md 的侧栏式）；`interactive=False` 让审批作为事件由 TUI 渲染（而非阻塞 input()）。

### 调试中踩的坑（记录）
- `CommandPalette._render` 方法名与 Textual `Widget._render` 冲突，覆盖后返回 None 导致 `'NoneType' object has no attribute 'render_strips'` -> 重命名为 `_refresh`。
- `self._running` 与 Textual `App._running`（app 运行标志）冲突，启动即 True 导致 `on_input_submitted` 被跳过 -> 重命名为 `self._chat_running`。
- 在 Input reactive 回调内直接 `update()` 补全面板触发 None-visual 重入 -> 用 `call_after_refresh` 延迟。
- 给补全面板固定 `height: 5`（非 auto），避免内容变化引发整屏重排。

### 验证
- Headless `run_test` 冒烟（Textual 测试框架）：挂载；`/` 列出全部 16 命令；`/ses`、`/session `、`/memory ` 子命令补全正确；Tab 接受补全（`/mem` -> `/memory add `）；`/memory list` dispatch 落地（对话新增结果）；`/approval full` 切 mode 成功；F1 帮助；未知命令不崩溃。
- `python -m app.cli --help` 正常。
- `python -m unittest discover tests`：**226 测试全过**，无回归。

### 修改文件
- 新增：`app/cli/app.py`、`app/cli/widgets.py`、`app/cli/__main__.py`（重写）；`app/cli/__init__.py`（空）。
- 删除：旧 `app/cli/main.py`（stdlib REPL，被取代）。
- `doc/progress.md`。

### 注意事项
- CLI 仍 `buildRuntime(interactive=False)` 启动 scheduler；若与 webserver 同时运行会双 host（pre-existing，见 scheduler 接入说明）。CLI 独立运行时自含 scheduler。
- 审批 reject 目前用固定原因 `"rejected by user"`（WebGUI 有原因输入框，CLI v1 简化）。
- assistant 消息按纯文本流式渲染（未做 Markdown 解析）；工具卡片用 Rich Panel。
- 无 `/scheduler` 命令（scheduler 管理仍走 webserver `/tasks` 或 Python API）。

## WebGUI 构建迁移：移除运行时 Babel，改用 esbuild + 本地字体

### 背景
WebGUI (`app/webgui/index.html`) 此前用 `@babel/standalone` 在浏览器里**运行时转译**整段 JSX（约 130KB），首屏需先下载 Babel 编译器（~400KB）再编译，白屏明显；同时 Google Fonts CDN (`fonts.googleapis.com`/`fonts.gstatic.com`) 在部分网络下不可达，字体加载阻塞渲染。

### 改动
- **JSX 改为构建时编译**：抽出 `<script type="text/babel">` 内容为 `app/webgui/app.jsx`（1394 行，无 import，仍使用全局 `React`/`ReactDOM`/`marked`）。新增 `scripts/build-webgui.sh`，用本地 `esbuild`（devDependency）以 classic JSX transform 编译为 `app/webgui/app.js`（minify + sourcemap，52KB）。`index.html` 改为 `<script src="/static/app.js">`。
  - 一次性构建耗时 ~12ms（对比运行时 Babel 每次打开页面都编译）。
  - 支持 `--watch`：`./scripts/build-webgui.sh --watch` 修改即重编。
- **字体本地化**：新增 `scripts/fetch-fonts.py`，从 jsDelivr 的 `@fontsource` 包下载 IBM Plex Sans/Mono/Serif 的 latin 子集 woff2（11 个文件，236KB）到 `app/webgui/fonts/`，生成 `app/webgui/fonts.css`。`index.html` 用 `<link rel="stylesheet" href="/static/fonts.css">` 替换 Google Fonts 三行 link。CJK/符号字形仍走 CSS 字体栈回退到系统字体。
  - 注：`fonts.gstatic.com` 在本机被拒连（Connection refused），故改用可达的 jsDelivr 源。
- **package.json**：新增，仅 `esbuild` 一个 devDependency；提供 `npm run build:webgui` / `watch:webgui`。`npm prune` 清理了 `npm init` 残留的无关依赖。
- `.gitignore`：新增 `app/webgui/*.map`（sourcemap 产物）；`app.js` 提交入库以支持克隆即运行。

### 验证
- `node --check app/webgui/app.js` 通过；输出含 356 个 `React.createElement`、0 个 `jsx-runtime`、0 处残留 JSX。
- 启动 `python -m app.webserver --port 8799`：`/health` 200；`/static/app.js` 200 (51996b, text/javascript)；`/static/fonts.css` 200 (2043b, text/css)；`/static/fonts/ibm-plex-sans-latin-400-normal.woff2` 200 (22588b, font/woff2)；首页引用 `/static/app.js`、`/static/fonts.css`，无 babel、无 Google Fonts。
- `index.html` 由 2023 行降至 625 行。

### 修改文件
- 新增：`app/webgui/app.jsx`、`app/webgui/app.js`、`app/webgui/fonts.css`、`app/webgui/fonts/`、`scripts/build-webgui.sh`、`scripts/fetch-fonts.py`、`package.json`、`package-lock.json`。
- 修改：`app/webgui/index.html`（移除 babel 与 Google Fonts，改引用本地 app.js/fonts.css）、`.gitignore`、`doc/progress.md`。

### 注意事项
- 修改 `app/webgui/app.jsx` 后需运行 `./scripts/build-webgui.sh`（或 `--watch`）重新生成 `app.js`；`app.js` 为提交产物，esbuild 输出确定性，无源码改动时重编不产生 diff。
- 首次开发需 `npm install` 安装 esbuild；仅运行（不改 JSX）无需 npm。

## 修复：esbuild 暴露的 TDZ（`Cannot access 'S' before initialization`）

### 现象
切到 esbuild 构建后，WebGUI 首屏报 `ReferenceError: Cannot access 'S' before initialization`（`S` 是 minify 后的变量名），App 不渲染。

### 根因
`App` 中 `loadPermissions`/`openHistory`/`openTasks`/`createTask`/`cancelTask`/`toggleTaskRuns` 等 `useCallback` 的依赖数组里有 `[api]`，而 `const api = useCallback(...)` 定义在它们**之后**。`const` 有 TDZ，首次渲染求值 `[api]` 时 `api` 尚未初始化 -> 报错。
此前 `@babel/standalone` 把 `const` 降级为 `var`（hoisted、无 TDZ），掩盖了这个前向引用；esbuild 保留 `const`，问题暴露。

### 修复
将 `const api = useCallback(...)`（无依赖，可安全上移）提到 `loadPermissions` 之前。`app/webgui/app.jsx`。
写脚本对全部 `useCallback` 依赖数组做了静态审计（括号配平解析，处理单行/多行），确认无其它前向引用；`useEffect` 依赖亦无前向引用。

### 验证
- `node --check app.js` 通过；依赖审计输出 `OK`。
- Headless Chrome（`--headless=new --dump-dom`）加载页面：`#root` 渲染长度 1197，含 `sidebar`/`Start a Session`/`hero-mark`，chrome 日志无 `ReferenceError`。

## 多模态接入（M1/M2/M3，master 分支）

### 目标
在 Runtime 上新增多模态能力：图片输入、PDF 解析与分页预览、模型生成图片。方案 `plans/multimodal-master.md`，需求 `prompts/multimodal.md`。复用现有 Runtime，不重写。

### M1 图片输入
- `UserMessage` 加 `attachment_ids`（持久化）+ `images`（临时 ImageContent，不进 session JSON）。
- `AgentRuntime._prepare` 把未绑图片附件绑到当前 UserMessage（含历史迁移）。
- `ContextBuilder._hydrateImages` 按 attachment_ids 临时加载字节 + `ImageValidator`（MIME/大小/magic-byte）。
- `AnthropicAdapter`/`OpenAIAdapter` 生成原生图片 block。
- 前端 `PreviewModal`（img/iframe）+ 可点附件标签 + marked 渲染 `![](url)`。

### M2 PDF OCR + 解析分页预览
- `agent/documents/DocumentParser`：PDF 文本层质量判定 -> pdfplumber 本地 or pypdfium2 渲染 + 多模态 OCR fallback；DOCX/XLSX/文本。
- `LLMClient.visionMarkdown`：Anthropic `messages.stream()` 聚合（避 10 分钟限制）/ OpenAI image_url。
- `DocumentPreviewService` + `gateway/PreviewRouter`（`/attachments/{id}/preview*`）：后台解析 + digest 缓存。
- 前端 `ParsedPreview` 分页查看器 + PreviewModal 原文件/解析页签。

### M3 模型生成图片
- `GeneratedImage` + `ChatResponse.images` + `ImageEvent`。
- `OpenAIAdapter._extractImages` 提取 `message.images`（b64/url）。
- `AgentRuntime._persistGeneratedImages` 存为附件（source=model_generated）+ 发 ImageEvent。
- 前端 SSE `image` 事件 -> Step 内联 `<img>` + 入附件列表。

### 配置
`config/documents.json`（parse/vision/preview/image）+ `loadDocumentConfig`；补 master 缺失的 `config/system_prompt.md`/`soul.md` + `.gitignore` 例外。

### 验证
- 262 测试全过（227 基线 + 15 M1 + 12 M2 + 8 M3）。
- Headless Chrome：webserver HTTP 200，#root 正常渲染；`/attachments/x/preview` 不存在附件返 404。
- 依赖：OCR/图像生成需 `config/models.json` 配置支持视觉/图像生成的模型；本地文本 PDF 解析不依赖模型。

### 修改/新增文件
- 新增：`agent/documents/`（DocumentConfig/DocumentParser/MultimodalDocumentBackend/DocumentPreviewService）、`agent/attachments/ImageValidator.py`、`gateway/PreviewRouter.py`、`tests/test_multimodal_m1.py`、`tests/test_document_preview_m2.py`、`tests/test_generated_images_m3.py`、`doc/architecture-multimodal.md`、`doc/api-reference-multimodal.md`、`config/documents.example.json`、`config/system_prompt.md`、`config/soul.md`。
- 修改：`Messages.py`、`ChatResponse.py`、`StreamEvents.py`、`AgentRuntime.py`、`ContextBuilder.py`、两个 Adapter、`LLMClient.py`、`Attachment.py`、`GatewayServer.py`、`app/runtime/__init__.py`、`app/webgui/app.jsx+app.js`、`.gitignore`、`requirements.txt`。

### 提交
`ff3cb81`（M1）/ `8741898`（M2）/ `9f307ed`（M3）。

## 飞书机器人入口（app.feishu）

### 目标
新增第四入口「飞书机器人」，当前复用 `AgentRuntime.runChatStream`。

### 实现（已迁移至 Chat）
- `app/feishu/`：`lark.ws.Client` WebSocket 长连接收消息（免公网）；`FeishuChatStore` 将飞书 conversation ID 映射到 workspace-free Chat；`FeishuSender` 发/patch 互动卡片、发图、下载图；`FeishuBot` 使用 `runChatStream`，图片进入 Chat 附件。
- `__main__`：buildRuntime + getChatManager + loadFeishuConfig + 审批 full(auto, unattended) + bot.run。
- Chat 不暴露 workspace、文件、shell、skill 或 scheduler 工具，只允许附件与水源工具；full 模式仅自动批准白名单内需要审批的操作。
- 配置 `config/feishu.json`(gitignore)+`.example.json`；不再需要 `workspace_dir`；requirements 包含 `lark-oapi`。

### 验证
- 离线测试覆盖 config 抛错、Chat 映射、`runChatStream`、card JSON、on_event 节流/flush/图。
- 在线验收需用户填 app_id/app_secret（见 `doc/feishu-adapter.md`）；我无飞书账号无法在线测。

### 提交
`01a6729`（adapter）+ 后续 docs 提交。
## Chat：无 workspace 的纯对话域

### 目标
- 新增与 Session 平级的 Chat；只允许对话、附件与 Shuiyuan。
- Chat 不绑定 workspace，不允许文件 read/write/update、shell、skills 或 scheduler。
- Pet 改用 Chat；WebGUI 支持 Chat/Session 双模式。

### 实现
- 新增 `agent/chats/{Chat,ChatStore,ChatManager}.py`，持久化到 `data/chats/`，JSON 不含 workspace。
- `AgentRuntime` 新增 `runChat/runChatStream`。Chat 工具定义按白名单过滤，并在执行入口二次校验，伪造工具调用也无法进入审批或执行器。
- 新增 `/chats` CRUD；`/chat`、`/chat/stream`、`/chat/abort` 支持 `context_type=chat`；附件和预览 API 支持 `chat_id`。
- Pet 改存 `data/pet_chat.json` 并调用 `runChatStream`，移除 pet workspace。
- WebGUI 新增 Chat/Session 模式切换、无 workspace 的 Chat 创建流程、权限边界提示；Chat 模式隐藏 skills/tasks/slash commands，保留附件、预览、Shuiyuan 和审批 UI。
- 方案：`prompts/Chat.md`；架构：`doc/architecture-chat.md`；API：`doc/api-reference-chat.md`。

### 验证
- 新增 10 项 Chat 专项测试：持久化/CRUD、Gateway 路由、工具可见性、伪造调用拒绝、附件工具执行、Session 回归、Pet worker。
- 隔离目录执行 `python -m unittest discover`：**410 测试全过**。
- `npm run build:webgui` 成功；`app/webgui/app.js` 已更新。
- Runtime/Gateway 组合根 smoke：`GET /chats` 与 `GET /sessions` 均为 200。
- Headless Chrome 验证桌面 Session/Chat 与 390px 移动端 Chat 均正常渲染，模式切换、权限徽标和响应式折叠无溢出。

## 可配置 Shell + 平台发现 + Web GUI 选择器

### 目标
把 shell 从硬编码 `bash` 改为 Runtime 可配置项；按平台真实探测可用 shell
（unix: bash/sh/zsh/dash/fish + `/etc/shells`；windows: cmd/powershell/pwsh）；
在 Web GUI Runtime 设置页提供带补全的 shell 选择器。配置指定的 shell 未安装
时抛 `RuntimeConfigError`（遵循项目"配置读取失败必须抛明确异常"规则，不静默回退）。

> 这是 Step8 审计里 deferred 的 ShellRunner 平台抽象（原 `RunCommandTool`
> 硬编码 `bash`、脚本用 `source`/`declare -px`）。本次落地。

### 实现
- **新模块 `agent/shell/ShellProfiles.py`**（leaf 包，无 in-agent 依赖，被
  `agent.context` 与 `agent.tools` 共用，无环）：
  - `ShellProfile` ABC + 三个实现：`PosixShellProfile`（`. env.sh` 恢复、
    `export -p` 捕获，POSIX 可移植，bash/zsh/sh/dash 通用）、`CmdShellProfile`
    （`call env.bat` 恢复、`set > env.raw` 捕获、`finalizeEnv` 转成 `@set "K=V"`）、
    `PowerShellProfile`（JSON 往返：`ConvertFrom-Json` 恢复、`Get-ChildItem env:`
    + `ConvertTo-Json` 捕获）。
  - `discoverShells()`：unix 走 `shutil.which` + `/etc/shells`；nt 走
    `SystemRoot\System32\cmd.exe` + `shutil.which` 探 powershell/pwsh。
  - `defaultShell()`、`isShellAvailable(name)`、`resolveShell(name|None)`。
- **`agent/tools/WorkspaceTools.py`**：`ShellManager(shell_name=None)` 持有
  `ShellProfile`；env 文件后缀按 family（`.sh`/`.bat`/`.json`）；新增
  `runCommand(state, command, timeout)` 封装 wrapper 写文件 + subprocess +
  cwd 解析 + `finalizeEnv`，`RunCommandTool.execute` 调用它（接口签名不变）；
  新增 `setShell(name)`（重 resolve 并清空所有 per-session shell，因 env 格式
  跨 family 不兼容）、`configuredShell()`、`availableShells()`、`shellFamily()`。
  wrapper 写到 `data/shells/<sid>/wrapper<suffix>`，每条命令重写。
- **`agent/context/RuntimeConfig.py`**：新增可选 `shell` 字段。存在则必须非空
  str 且 `isShellAvailable` 通过，否则 `RuntimeConfigError`；缺省 None=自动发现。
  向后兼容现有 runtime.json。`shell` property（无括号访问，同其它字段）。
- **`config/runtime.example.json`**：加 `"shell": "bash"`。
- **`app/runtime/__init__.py`**：`buildRuntime` 传 `rc.shell` 给 ShellManager；
  新增 `reloadShell()`（镜像 `reloadModels`：reload RuntimeConfig + `setShell`）；
  `buildGatewayApp` 传 `shell_reloader=reloadShell`。
- **`gateway/ConfigRouter.py`**：`RuntimeConfigPayload` 加 `shell: str|None`；
  `putRuntime` 写后 reload，shell 变更时调 `shell_reloader`；reload 抛错改 400
  返回明细（不再静默吞）。新增 `GET /config/shells` 返回 `[{name,path,family,version}]`。
- **`gateway/GatewayServer.py`**：`createGatewayApp` 加 `shell_reloader` 形参，
  传给 `ConfigRouter`。
- **`app/webgui/app.jsx` RuntimeTab**：fetch `/config/shells`；shell 字段用
  `<input list="shell-list">` + `<datalist>`（浏览器原生补全="选项补全"），
  选项显示 `name - path [family]`；空串归一为 null（auto）；保存失败展示 400
  detail。`npm run build:webgui` 重建 `app/webgui/app.js`。

### 验证
- 新增 `tests/test_shell_profiles.py`（discovery + 三类 profile wrapper 内容 +
  cmd finalizeEnv 转换 + 模拟 windows 发现 + ShellManager setShell/run_command）。
- 新增 `tests/test_runtime_config_shell.py`（shell 可选/有效/未安装抛错/空串/
  非串/reload 生效）。
- `tests/test_step8_tools.py` 全部通过（默认 shell 下 run_command/env 持久化/
  cwd 边界/lazy restore 回归）。
- 隔离目录执行 `python -m unittest discover`：**447 测试全过**。
- `npm run build:webgui` 成功；打包后 `app/webgui/app.js` 含 shell 选择器。
- Smoke：`discoverShells()` 本机返回 bash/zsh/sh/dash/rbash/screen/tmux；
  `ShellManager()` auto=bash、`ShellManager("sh")`=sh；`GET /config/shells` 200。

### 注意事项
- POSIX 路径在本机可实跑验证；cmd/powershell 仅靠构造正确性 + 单元断言
  （无 Windows 环境实跑）。powershell env 用 JSON 往返避免引号转义地狱。
- 切换 shell 会清空现存 per-session shell（env 格式不兼容），活跃 session 需
  重新 `new_shell`——UI/文档已说明。
- `shell` 为可选字段，现有 runtime.json 无需改动即可继续工作。
- 架构：`doc/architecture-shell.md`；API：`doc/api-reference-shell.md`。

## 桌宠：默认浅色主题 + 默认右上角位置

### 目标
- 桌宠默认使用浅色主题（保留 nocturne 深色作为可选项）。
- 桌宠默认出现在屏幕右上角；拖动后记住位置，下次启动恢复。

### 实现
- **`app/pet/Theme.py`**：改为数据驱动调色板。`_LIGHT`（默认）与 `_NOCTURNE`
  两个调色板 dict，`setTheme(name)` 重绑模块级颜色常量；新增
  `availableThemes()`/`currentTheme()`。各调色板新增 `ACCENT_RGB`/`GLOW_RGB`/
  `INK_RGB` 元组供 `_ChatCard` 绘制 glow/hairline 用。`globalQss()`/
  `documentStyleSheet()` 在调用时读取当前调色板。`pre` 代码块背景从硬编码
  `#0c100f` 改为 `{SURFACE_SOFT}`，浅色下文字才可见。
- **`app/pet/ChatBubble.py`**：`_ChatCard.paintEvent` 的 glow（mint/indigo）、
  hairline、流式光标颜色从硬编码 rgb 改为调色板常量（`ACCENT_RGB`/`GLOW_RGB`/
  `INK_RGB`/`ACCENT`）。
- **`app/pet/PetConfig.py`**：`PetSettings` 加 `theme: str = "light"` 与
  `position: list[int] | None = None`；`loadPetSettings` 校验 position。
- **`app/pet/PetWindow.py`**：新增 `moved = pyqtSignal(QPoint)`，拖动释放
  （X11 `move()` 与 Wayland `startSystemMove` 均覆盖）时发出新位置。
- **`app/pet/PetApp.py`**：`_placeWindow()` 启动时恢复已保存位置，否则默认
  屏幕右上角（`right - width - 20, top + 20`）；`_onPetMoved` 持久化位置；
  `_toggleChat` 给聊天气泡 x 加上右边缘 clamp，避免宠物贴右时气泡溢出。
- **`app/pet/SettingsDialog.py`**：新增「外观」tab，主题选择器（浅色/深色），
  提示"切换后重启生效"；`_collectPet` 带上 theme 与 position。
- **`app/pet/__main__.py`**：`setTheme(loadPetSettings().theme)` 在导入 PetApp
  之前执行（ChatBubble 在导入时绑定 Theme 颜色常量，必须先选好调色板）；
  主题切换重启生效。

### 验证
- offscreen 跑 `python -m app.pet`：buildRuntime 通过，打印"桌宠已启动"并进入
  exec（timeout 124=正常）。
- smoke：默认 `theme=light`；窗口位置 (659,20)=屏幕右上角（799-120-20, 0+20）。
- nocturne 路径：settings 设 nocturne 后按 `__main__` 导入顺序，ChatBubble 绑定
  的 `ASST_BUBBLE=#141a18`、`ACCENT_RGB=(164,232,203)` 即 nocturne 值。
- `python -m unittest discover`：447 测试全过。

### 注意
- 主题为"重启生效"（非实时切换）：ChatBubble 在导入时按值绑定颜色常量，
  `setTheme` 必须先于 PetApp 导入。实时切换需改为 `Theme.X` 动态访问 +
  重新渲染所有气泡，本次未做。
- 位置持久化在 `data/pet_settings.json`；首次启动无文件=默认右上角。

## MCP 客户端接入（agent/integrations/mcp/）

### 目标
让 sjtuclaw agent 能加载外部 MCP server（stdio/sse/streamable_http），把其工具
自动注册为 sjtuclaw `Tool`，统一经 `ToolExecutor` 调度。此前 `mcp/` 目录只是
Skill 根，无真 MCP 客户端。移植自 sjtu-agent `extensions/mcp_client.py`。

### 实现
- **`agent/integrations/mcp/MCPConfig.py`**：`MCPServerConfig`（id/enabled/transport
  stdio|sse|streamable_http/command/args/env/cwd/url/headers/timeout/call_timeout/
  sse_read_timeout/safety 默认 shell）+ `loadMCPConfig()` 读 `config/mcp.json`
  （`{"servers":{id:{...}}}`）。缺失返 []（可选配置）；存在但 malformed/字段非法
  抛 `MCPConfigError`（严格，符合项目配置纪律）。enabled=False 过滤。
- **`agent/integrations/mcp/MCPClient.py`**：同步适配异步 `mcp` SDK。
  - `_runAsync(coro_factory)`：无运行循环则 `asyncio.run`；有（被 async 上下文
    调用）则守护线程跑独立 loop + Queue 回传结果。
  - `_openSession(server)`：async context manager，按 transport 走
    stdio/sse/streamable_http，`ClientSession.initialize()`。短生命周期（每次
    discover/call 开新 session）。
  - `discoverTools()` -> `list[MCPToolInfo]`：每个 enabled server `list_tools()`，
    `public_name = mcp__{sanitize(server)}__{sanitize(tool)}`；失败 server 生成
    `__status__` 合成工具报告原因。缓存结果。
  - `callTool(public_name, args)` -> `MCPToolResult`：查 meta，开短 session
    `call_tool(..., read_timeout_seconds=...)`，content 聚合，`isError`->`ok`。
  - `_sanitize`：非字母数字下划线->`_`。
- **`agent/integrations/mcp/MCPToolAdapter.py`**：`MCPToolAdapter(Tool)` 包装一个
  `MCPToolInfo`；`definition` 返回 `ToolDefinition(safety_level=server.safety
  默认 shell)`；`execute` 调 `MCPClient.callTool` -> `ToolResult`。
- **`app/runtime/__init__.py`**：buildRuntime 里水源注册段后加 MCP 注册：
  `loadMCPConfig()` -> `if servers: MCPClient(servers).discoverTools()` -> 逐个
  `register(MCPToolAdapter(...))`，stderr 打印工具数/server 数。MCP 工具
  **Session-only**（不动 `CHAT_ALLOWED_TOOL_NAMES`）。
- **`config/mcp.example.json`**：示例（stdio filesystem + streamable_http）。

### 验证
- 新增 `tests/test_mcp_client.py`（16 项）：`_sanitize`、`loadMCPConfig`
  （缺失/enabled 过滤/http 解析/非法 transport 与 safety 抛错/坏 JSON 抛错）、
  `_runAsync`（无循环 + 有循环两条路径）、`discoverTools`（命名/schema/失败
  server->status 合成工具，用 mock async session 不起真实子进程）、`callTool`
  （ok/error/未知工具）、`MCPToolAdapter`（definition safety/execute ok+error）。
- 隔离目录 `python -m unittest discover`：**463 测试全过**（+16）。
- buildRuntime smoke：无 `config/mcp.json` 时 MCP 块优雅跳过（26 个已注册工具，
  0 个 mcp 工具），启动正常。
- `mcp` 1.28.1 已装，无需 pip。

### 注意
- MCP 工具默认 `safety=shell`（外部命令不可信，走 ApprovalManager）；config 里
  per-server `safety` 可覆盖为 `read_only`/`write`。
- MCP/Canvas 工具 Session-only，不进 Chat 白名单（Chat=轻量对话+附件+水源）。
- 短生命周期 session 模式（每次 call 开新 session）避免长驻子进程的已知 bug。
- 失败 server 不静默丢弃，生成 `__status__` 工具让 agent 报告原因。
- 本次只做 MCP **客户端**（接入外部 server）；未做 MCP server（暴露 sjtuclaw 工具）。
- 架构：`doc/architecture-mcp.md`；API：`doc/api-reference-mcp.md`。

## Canvas LMS 工具集（agent/integrations/canvas/）

### 目标
让 sjtuclaw agent 能查 SJTU Canvas（oc.sjtu.edu.cn）课程/作业/通告/测验/待办/文件
并下载文件到 workspace。镜像 `agent/integrations/shuiyuan/` 结构，移植自 sjtu-agent
`canvas_client.py`（requests->httpx，精简掉重型 normalize，agent 直接读紧凑 JSON）。

### 实现
- **`agent/integrations/canvas/CanvasConfig.py`**：`CanvasConfig`（base_url 默认
  `https://oc.sjtu.edu.cn`、token）+ `hasToken`（空/`YOUR_` 前缀视为无）+
  `loadCanvasConfig()`（缺失返默认）+ `saveCanvasConfig()`。
- **`agent/integrations/canvas/CanvasClient.py`**：httpx + Bearer token 的精简 REST 客户端。
  - `CanvasError(code, message, status_code)`；token 缺失抛 `missing_token`。
  - `_getJson` / `_getAllPages`（解析 `Link` 头 `rel=next` 分页，封顶 20 页；
    httpx 无 `response.links`，自写 `_nextLink`）。跟随 next 链时 `params=None`
    保留 URL 自带 query（`params={}` 会清空 query，已修）。
  - 方法（返回紧凑字段 dict）：`listCourses`、`listAssignments`、
    `listAnnouncements`、`listQuizzes`、`getTodo`、`listFolders`、`listFiles`、
    `getFile`、`downloadFile`（流式 8192 分块）、`getCourseUpdates`（聚合）。
  - `__init__` 接受可选 `transport`（注入 httpx.MockTransport 供测试）。
- **`agent/integrations/canvas/CanvasTools.py`**：8 个 `Tool` 子类镜像 ShuiyuanTools：
  `ListCoursesTool`/`ListAssignmentsTool`/`ListAnnouncementsTool`/
  `ListQuizzesTool`/`GetTodoTool`/`ListFilesTool`/`GetCourseUpdatesTool`
  （均 `read_only`）+ `DownloadFileTool`（`write`，用 `WorkspaceManager` 的
  `PathResolver` 把 `target_path` 解析到 workspace 内并校验，拒绝绝对/穿越/
  符号链接逃逸）。错误（CanvasError/PathResolverError/参数错）->
  `ToolResult(is_error=True)`。
- **`app/runtime/__init__.py`**：buildRuntime 里 MCP 段后加 Canvas 注册：
  `loadCanvasConfig()` -> `if hasToken: CanvasClient(...) -> 注册 8 工具`，
  stderr 打印；无 token 打印提示。Canvas 工具 Session-only。
  - **修复**：补 `import sys`（Shuiyuan else 块的 `file=sys.stderr` 之前因
    有 API key 未触发，是潜在 bug；Canvas else 触发后暴露，已修）。
- **`config/canvas.example.json`**：`{"base_url":"https://oc.sjtu.edu.cn","token":""}`。

### 验证
- 新增 `tests/test_canvas.py`（13 项）：`CanvasConfig`（缺失/有效/占位 token）、
  `CanvasClient`（httpx.MockTransport 测 listCourses 分页、401->invalid_token、
  listAssignments、getFile+downloadFile 流式）、`CanvasTools`（ListCoursesTool
  ok+error、DownloadFileTool 落盘到 workspace sub/、拒绝 `../` 穿越、无 workspace
  报错）。
- 隔离目录 `python -m unittest discover`：**476 测试全过**（+13）。
- buildRuntime smoke：无 canvas.json 时 Canvas 块优雅跳过（26 工具，0 canvas）；
  Shuiyuan 有 key 时 9 个水源工具正常注册。
- token 用户手填（Canvas profile > Settings > Approved Integrations），**绕开
  jAccount SSO**；不接 phycai/aihaoke/icourse 爬虫。

### 注意
- Canvas 工具 Session-only（不进 Chat 白名单）。
- `downloadFile` 用鉴权 client 流式下载（Canvas CDN URL 可能需 Bearer）；
  目标路径强制在 workspace 内（PathResolver 沙箱）。
- 精简设计：返回紧凑字段而非 sjtu-agent 的全量 normalize，让 agent 自行解读。
- 架构：`doc/architecture-canvas.md`；API：`doc/api-reference-canvas.md`。

## 重构：外部集成归到 agent/integrations/，删除 finance

### 目标
`agent/` 语义过载（混了核心 runtime 机器与外部服务集成）。把外部集成统一归到
`agent/integrations/`，与核心机器分开；master 上的空 `agent/finance/`（WIP 已在
stash@{0}）删除。

### 实现
- `git mv`：`agent/{shuiyuan,canvas,mcp}` -> `agent/integrations/{shuiyuan,canvas,mcp}`
  （git 识别为 rename，历史保留）。
- 新增 `agent/integrations/__init__.py`（包标记 + 说明）。
- 全量 sed 更新 import：`agent.shuiyuan`->`agent.integrations.shuiyuan`、
  `agent.canvas`->`agent.integrations.canvas`、`agent.mcp`->`agent.integrations.mcp`
  （`.py` 文件）+ 路径引用（`agent/mcp/`->`agent/integrations/mcp/` 等，`.md` 文件）。
- 删除 `agent/finance/`（仅 `__pycache__`，无 .py、无引用、未跟踪；WIP 在 stash）。

### 验证
- `python -m unittest discover`：**476 测试全过**（行为不变）。
- buildRuntime smoke：26 工具（9 水源 + 17 内置），canvas/mcp 无配置时跳过，正常。
- 现在结构清晰：`agent/` = 核心机器（runtime/context/tools/sessions/chats/providers/
  scheduler/approval/attachments/memory/persistence/workspace/skills/documents），
  `agent/integrations/` = 外部服务连接器（shuiyuan/canvas/mcp）。

## 重命名 shuiyuan-mcp skill 并移除 mcp/ Skill 根

`mcp/shuiyuan-mcp` 是个纯 prompt 的 SKILL.md（教 LLM 用原生水源工具），与 MCP 协议
无关，`-mcp` 后缀误导；且 `mcp/` Skill 根名与 `agent/integrations/mcp/` 真 MCP 客户端
撞名。整合到主 skill 根：
- `git mv mcp/shuiyuan-mcp skills/shuiyuan`；frontmatter `name: shuiyuan-mcp`->`shuiyuan`。
- SkillLoader 移除 `MCP_ROOT`，只扫 `skills/`（`skillNames`/`skillDirectory`）。
- 删空 `mcp/` 根；测试 `SkillLoaderMcpScanTest`->`SkillLoaderDiscoveryTest`
  （删 `test_mcp_root_constant_exists`，保留发现测试，断言改 `shuiyuan`）。
- prompts/shuiyuan/*.md 引用 `shuiyuan-mcp`->`shuiyuan`（顺带修 community-reading-plan
  里 `skills/shuiyuan-mcp/references` 的错误路径）。
- 全量 476 测试通过；SkillLoader 发现 `shuiyuan` skill 于 `skills/shuiyuan`。

## 修复 Session 无法正确解析 PDF（读取链路接入 DocumentParser）

### 问题
Session 里读取 PDF 走的是死路：ContextBuilder 把模型导向 `read_attachment`，
但 `ReadAttachmentTool` 见 `application/pdf` 非文本 MIME 直接返回 "binary, not
decoded" 并改指 `copy_attachment_to_workspace`+`read_file`；而 `ReadFileTool` 对
原始 PDF 字节 `decode("utf-8", errors="replace")`，输出 `%PDF-1.7...` 乱码。
`DocumentParser`（pdfplumber，实测能干净提取文本）只接到了 webgui 预览面板
（`DocumentPreviewService`），从未进入 LLM 可调用的读取链路。复现：同一份含关键词
`WATERMELON` 的 PDF，`read_attachment`/`read_file` 都看不到关键词，直接喂
`DocumentParser` 则正常。

### 修复
- **主修（读取链路）**：`ReadAttachmentTool` / `ReadFileTool` 新增可选
  `document_parser: DocumentParser | None = None`。对 PDF/DOCX/XLSX（新助手
  `_isDocument` + `_DOCUMENT_EXT`）调用 `parser.parseAttachment(...)` 返回结构化
  文本（`_formatParsedDocument` 按 max_bytes 截断），解析失败回退为错误/原行为。
  `buildRuntime` 把已有的 `_document_parser` 注入两个工具。无 parser 时保持原
  "binary, not decoded" / UTF-8 解码行为（向后兼容测试与 CLI）。
- **次修（路由误判）**：`DocumentParser._pdfNeedsMultimodal` 移除
  `average_chars < 40` 子句。短但干净的文本层（幻灯片标题、稀疏页）不应被强转
  OCR；扫描件（0 字符）仍由 `blank_ratio >= 0.5` 捕获走 OCR。此前该子句使短文本
  PDF 在无 multimodal backend 时直接抛 `requires automatic OCR fallback`。

### 文件
- `agent/documents/DocumentParser.py`：移除 `average_chars` 路由子句。
- `agent/tools/WorkspaceTools.py`：导入 DocumentParser；新增 `_DOCUMENT_EXT`、
  `_isDocument`、`_formatParsedDocument`；两个工具构造器加 `document_parser` 参数
  与解析分支。
- `app/runtime/__init__.py`：`ReadFileTool`/`ReadAttachmentTool` 注入 `_document_parser`。
- `tests/test_read_document_tools.py`（新）：read_attachment/read_file 解析 PDF +
  向后兼容 + 文本文件仍走解码。
- `tests/test_document_preview_m2.py`：`test_pdf_auto_short_clean_text_stays_local`
  路由回归。

### 验证
- 全量 **480 测试通过**（+5 新测试），无回归。
- 复现脚本：注入 parser 后 `read_attachment`/`read_file` 均返回 `WATERMELON`；
  `auto` 路由对短文本 PDF 走 `local`；无 parser 时仍回退 "binary, not decoded"。

---

## webgui / webserver UI 风格外置到 config/（独立文件）

### 背景
- webgui 与 webserver 共用同一套 SPA（`app/webserver/server.py` 只 serve
  `app/webgui/index.html`），主题元数据写死在前端 `THEMES` 数组，颜色在
  `app.css` 的 `[data-theme]` 块，默认 `nocturne`，用户选择存 localStorage。
- 要"分别配置"需区分入口：桌面 `?entry=webgui`，浏览器默认 `webserver`。

### 实现（scope = 主题列表 + 默认；颜色仍留 app.css）
- `app/webgui/UiConfig.py`：`UiTheme`/`UiConfig` dataclass +
  `loadUiConfig(entry)`（读 `config/{entry}.json`，缺失返默认，损坏抛
  `UiConfigError`）+ `defaultUiConfig()`（6 主题回退，与 app.jsx 同步）。
- `config/webgui.example.json`（默认 `linen`）+ `config/webserver.example.json`
  （默认 `nocturne`）入库；本地同名 `.json` 覆盖（`config/*.json` 被 gitignore，
  遵循项目约定）。
- `app/webserver/server.py`：`_renderIndex(entry)` 把 `loadUiConfig` 结果
  序列化为 `<script>window.__UI_CONFIG__=...</script>` 注入 index.html 的
  `</head>` 前；`/`、`/ui`、404 fallback 改用 `HTMLResponse`（原
  `FileResponse`）并按 `?entry=` 选配置；配置出错注入 `null`，SPA 回退。
- `app/webgui/app.jsx`：`THEMES` 改为从 `window.__UI_CONFIG__` 派生（缺失
  回退 `FALLBACK_THEMES`），新增 `DEFAULT_THEME`；`normalizeTheme` 回退改
  `DEFAULT_THEME`。UITab/主题切换按钮等引用 `THEMES` 不变。已用
  `./scripts/build-webgui.sh` 重建 `app.js`。
- `app/webgui/__main__.py`：桌面 URL 改 `/?entry=webgui`。

### 设计要点
- 服务端注入而非 client fetch：无主题闪烁，app.jsx 改动最小（`THEMES` 仍是
  const，仅来源变为注入配置）。未加 `/config/ui` 端点（注入已满足，YAGNI）。
- 缺失 `.json` -> 回退 `.example.json`（入库，开箱即用 per-entry 默认）；两者皆无
  -> 硬编码默认；损坏 -> 抛错（项目约定）。

### 验证
- `tests/test_ui_config.py`（10 测试）：loader 默认/自定义/损坏/非法 entry +
  `_renderIndex` 按入口注入 + 出错注 `null`。
- 全量 **490 测试通过**（+10），无回归。

---

## CLI Ctrl+C：单击 abort，双击退出

### 背景
- Runtime 的 abort 是协作式取消：`AgentRuntime.abort(session_id)` 设置每个
  session/chat 的 abort event，agent loop 在 LLM 回合边界、工具执行前后、approval
  等待中检查并收尾。
- Web UI 已有 `/chat/abort` 入口，但 Textual CLI 原先把 `Ctrl+C` 直接绑定为
  `quit`，运行中无法先请求 abort。

### 实现
- `app/cli/app.py`
  - `Ctrl+C` 绑定文案改为 `Abort / Quit`。
  - 新增 `_abort_or_quit()`：
    - 没有正在运行的 chat/session 时直接退出。
    - 正在运行时第一次 `Ctrl+C` 调用 `runtime.abort(session_id)`，状态切到
      `aborting`，并提示 1.5 秒内再次按 `Ctrl+C` 可退出。
    - 1.5 秒窗口内第二次 `Ctrl+C` 直接退出 CLI。
  - `send_chat()` 开始和 `on_chat_finished_msg()` 完成时重置 abort 状态。
  - `ApprovalModal` 增加 `Ctrl+C` 绑定，弹窗抢焦点时也会触发同一套 abort/quit
    逻辑并关闭弹窗。
  - help 文案更新为 `Ctrl+C abort/quit`。
- `tests/test_cli_abort.py`
  - 覆盖第一次 `Ctrl+C` 只 abort、第二次退出、超时后再次 abort、空闲时直接退出。

### 验证
- `python -m py_compile app/cli/app.py`
- `python -m unittest tests.test_cli_abort tests.test_chat tests.test_command_families`
  通过 **38 测试**。
- `python -m unittest discover -s tests` 通过 **504 测试**。
- `git diff --check` 通过。

---

## per-context approval mode 持久化（session + chat）

### 背景
- `permission mode`（ask/accept_edits/plan/full）原是全局共享、且不持久化：`setPermissionMode`
  只改内存，重启丢失。pet 有自己的 `approval_mode` 设置，但 session/chat 没有。
- 用户要求 session 和 chat 的 approval 都持久化；pet 是 chat、无须 approval；飞书聊天走同一
  chat 持久化机制、无须单独处理。采用 per-context 持久化（避免全局 file 互相 clobber）。

### 实现
- `Session`/`Chat` 各加 `approval_mode` 字段（默认 `ask`），存入 `SessionStore`/`ChatStore`
  的 json（`toDict`/`fromDict` 加字段；旧文件回退 `ask`）。
- `AgentRuntime._prepare`/`_prepareChat` 激活时 `_applyApprovalMode(ctx.approval_mode)` 把当前
  context 的模式套用到共享 `ApprovalManager`（仅 in-memory，不写全局 config）。
- `IntentExecutor.fulfill(intent, owner_id, owner_type)` 新增上下文参数；构造函数加
  `chat_manager`。`set_permission_mode`（`/approval <mode>`）除内存套用外，把模式写回当前
  session/chat 的 `approval_mode` 并 `save`（per-context 持久化）。
- `CommandDispatchRequest` 加 `context_type`；`CommandRouter` 传 `owner_id`/`owner_type` 给
  `fulfill`；CLI `fulfill` 传当前 `session_id`；`IntentExecutor` 构造点（runtime/cli）注入
  `chat_manager`。
- webgui `changeMode` 发 `session_id` + `context_type`（修正参数名遮蔽 `mode`）。
- 飞书：`FeishuChatStore.getOrCreate` 把 chat 的 `approval_mode` 设为 `full`（无人值守 bot，
  走同一 chat 持久化，无须单独持久化代码）。
- `setPermissionMode` 本身不变（仍是 in-memory setter）——持久化由 context 承担。

### 设计要点
- per-context：每个 session/chat json 存自己的模式，激活时套用。feishu 的 `full` 存在它自己
  的 chat json，不污染 webgui 的 session/chat；pet（chat、无 approval）有 mode 但不用。
- 无 `persist=False` 特例：持久化统一走 context，pet/feishu 无单独代码路径。
- 旧 session/chat 文件无 `approval_mode` 字段 -> 回退 `ask`（向后兼容）。

### 验证
- `tests/test_approval_mode_persistence.py`（7 测试）：store 持久化 + 旧文件回退 + IntentExecutor
  per-context 写回（session/chat/无 owner）。
- 全量 **526 测试通过**（+7），无回归。

---

## memory 加 name 字段；add/delete/list 按 name 操作

### 改动
- `Memory` 加 `name` 字段（默认 `""`，向后兼容旧文件）+ `name` property。
- `MemoryStore.add(name, content)`（原 `add(content)`）；新增 `findByName(name)`；
  `_saveSingle`/`_loadSingle` 持久化 `name`（旧文件回退 `""`）。
- `/memory` 命令（MemoryCommands）：
  - `add <name> <content>`--首 token 为 name，其余为 content；缺一报错。
  - `list`--每行 `name  id  content`（同时列出 name 和 id）。
  - `delete <name>`（默认按 name）或 `delete --id <id>`（按 id）。按 name 命中多个时报错并
    提示用 `--id` 消歧；无命中报错。

### 设计要点
- name 是短标签，便于 `delete <name>`；id 仍可用于消歧（`--id`）。
- 不强制 name 唯一--重复时 delete-by-name 报歧义并提示 id。
- ContextBuilder 的 `[Memory] {content}` 注入不变（未要求改）。

### 验证
- `tests/test_command_families.py` MemoryCommandTest：add(name,content)、list 含 name+id、
  delete by name、`delete --id`、歧义 name 报错、add 缺 name/content 报错。
- 全量 **528 测试通过**（+2），无回归。

---

## /task slash 命令（web UI + CLI 共享，name-based 管理）

### 改动
- 新增 `/task` 命令族（`TaskCommands.py`），注册到 `CommandRegistry`--web UI 的 slash
  弹窗和 CLI 自动发现，无须改前端/CLI 代码。
  - `add <name> --cron "<expr>" <prompt>`（recurring）或 `--at "<iso>" <prompt>`（one-shot）。
  - `list`--列出当前 owner 的 task（`name  id  schedule  status`）。
  - `delete <name>`（默认按 name）或 `delete --id <id>`；同名多个报歧义并提示 `--id`。
- task 已有 `name` 字段（创建时必填）、list 已返回 name+id--本次补齐 name-based delete +
  slash 命令入口（之前只走 webgui 面板 / `/tasks` HTTP）。
- owner-scoped：`/task` 按 `parsed.session_id` + `parsed.context_type` 限定作用域，只
  操作当前 session/chat 的 task，不跨 owner。
- `ParsedCommand` 加 `context_type` 字段；`CommandRegistry.dispatch(input, session_id,
  context_type)` 透传；`CommandRouter` 把 `req.context_type` 传入（CLI 默认 session）。

### 设计要点
- 与 `/memory` 同构：name 为主标识，`--id` 消歧，owner-scoped 查找。
- task 走 HTTP/UI 已有（webgui 面板按 id 删仍可用）；slash 命令是补充入口，主要服务 CLI
  与 web UI 的 slash 弹窗。
- webgui slash 弹窗本身是 session-only，`context_type` 默认 `session`，与 task 作用域一致。

### 验证
- `tests/test_task_commands.py`（7 测试）：add(cron/at)、list(name+id+owner-scoped)、
  delete by name、`--id`、歧义报错、缺 schedule 报错、无 owner 报错。
- 全量 **535 测试通过**（+7），无回归。

---

## Shuiyuan DeepSearch Workflow 智能体中心化升级

### 目标
把 `shuiyuan_deepsearch` 从"plan → 并行搜索(摘要发掘补搜词)→ 统一读帖 → 综合"升级为
**agent 中心化轮次**:每轮一个 agent 负责一个查询 → 搜索 → 读未见主题全文 → digest
(摘要/发现/相关帖/补搜词)→ 下一轮用从正文发掘的补搜词。借鉴水源社区 Deep Research
浏览器扩展的设计,同时保持一次性有界、只读安全契约不变(零 agent 框架改动)。

### 改动
- `agent/workflows/ShuiyuanDeepSearchWorkflow.py`(核心重写):
  - `run()` 改为轮次循环:每轮并行 `agents_per_round` 个 agent,错峰启动
    (`stagger_ms`),每 agent 搜索 → 读未见主题(`max_topics_per_query`/全局
    `max_topics` 双重封顶、`posts_per_topic` 帖、`max_read_length` 截断)
    → `_agentDigest` 从**正文材料**提炼 `{summary, findings, relevant_topics,
    followup_queries}` → 下一轮。
  - `_callWithRetry`:仅对 429 指数退避重试(检测 `ShuiyuanApiError` 消息,
    不改客户端),emit `run.progress stage=retry`。
  - `_plan` 带角度,同时接受 `{"queries":[{"q","angle"}]}` 与旧式字符串数组。
  - 输出新增 `agents`(每 agent digest)与 `followup_queries`,既有键不变。
  - 删除基于搜索摘要的 `_followupQueries` 与旧 `_searchQueries`/`_readTopics`。
- `agent/workflows/WorkflowConfig.py`:新增 `agents_per_round`(≤5)、
  `posts_per_topic`(≤8)、`max_read_length`(≤2000)、`stagger_ms`(≤5000);
  `loadWorkflowConfig` clamp 改为遍历 `HARD_MAX`(顺带补上 `max_tool_calls`)。
- `config/workflows/shuiyuan-deepsearch.example.json`:补新键默认值。
- `tests/test_workflows.py`:既有 `test_bounded_deduplicated_evidence` 配置补
  `stagger_ms:0`(保持快速);新增 4 个测试(agent digest+发掘轮、429 重试、
  plan 字符串/对象、读失败尽力而为)。
- `prompts/shuiyuan-deepsearch-hardening.md`:硬上限清单补新键。

### 注意事项
- 每 agent 读主题上限复用 `max_topics_per_query`,全局上限 `max_topics`,
  不新增冗余键。
- 读失败/429 均为尽力而为:单 agent 失败不杀死 run;全部失败才报错。
- `WorkflowBudgetExceeded`/`WorkflowAborted` 在 worker 线程内仍然正确传播(不吞)。
- 交互式追问会话、webgui 进度面板不在本次范围(后续可选)。

---

## ask_user 工具 —— LLM 向用户提问

### 目标
让 LLM 在任务中途调用 `ask_user(question, options?, allow_chat?)` 向用户提问并等待回答,
用户可选选项或自由文本(`chat about this` = 自由文本回答模式),答案作为 tool_result 回到
LLM 上下文,run 继续。**完整镜像审批(Approval)挂起架构**,零新线程/推送机制。

### 改动
- **新增 `agent/ask/`**:`AskRequest`(ask_id/session/tool_call/question/options/
  allow_chat/status/answer)、`AskStore`(`data/asks/`)、`AskManager`(createAsk/
  answer/waitForAnswer/expireDue;interactive 时 input() 同步提示;选项校验:
  options+not allow_chat 时答案必须命中其一,数字输入映射选项)。
- **新增 `agent/tools/AskUserTool.py`**:`ask_user`,`SAFETY_READ_ONLY`,
  chat/session 通用,参数 question(options 可选, allow_chat 默认 true)。
- **`StreamEvents.py`**:`AskUserRequiredEvent(ask_id, tool_call_id, question,
  options, allow_chat)` → SSE `{type:"ask_user", ...}`。
- **`AgentRuntime.py`**:`ask_manager` 参数;`_executeWithApproval` 顶部拦截
  ask_user → `_executeAskUser`(interactive 直接答 / web 模式 emit 事件 +
  waitForAnswer 轮询 / unattended 报错);答案作 `ToolResult` 回填;加入
  `CHAT_ALLOWED_TOOL_NAMES`。
- **`gateway/AskRouter.py`**:`GET /asks`、`GET /asks/{id}`、`POST /asks/{id}/answer`。
- **`GatewayServer.py`**:`_serializeEvent` 映射 + `createGatewayApp` 装配。
- **`app/runtime/__init__.py`**:建 `_ask_manager`(interactive 跟随)、注入
  AgentRuntime/Gateway、注册 AskUserTool、注册会话清理器、`getAskManager()`。
- **webgui(app.jsx + app.css)**:SSE 处理 `ask_user` → `pendingAsk` 状态;提问卡
  (选项按钮 + allow_chat 自由文本输入);`resolveAsk` POST /asks/{id}/answer,
  乐观清除;`tool_result` 匹配 `tool_call_id` 自动清除提问卡;composer/模型切换门控。
- **TUI(app/cli)**:`AskUserModal`(选项按钮 + 自由文本 Input),进程内
  `ask_manager.answer` 解析;`buildBundle` 注入 ask_manager。

### 验证
- `tests/test_ask_user.py` 6 项(AskManager 状态机/选项校验/超时、工具定义、
  /asks 路由校验、**runtime 集成**:mock LLM 一轮 ask_user → 挂起 → answer →
  恢复 → 最终输出含答案)。
- 回归 106 passed(chat/approval/workflow/ask/gateway/model/provider)。
- webgui bundle 重建 + `check:webgui` 同步通过。

### 注意事项
- 挂起期间 run 保持存活(轮询文件存储,`isOwnerBusy` 为 True,新消息排队)。
- 答案回填走现有 `ToolResultMessage`,LLMClient 循环零改动。
- 超时由 `AskManager.expireDue` 惰性执行(默认 300s),过期后 run 以
  "(expired)" tool_result 恢复,webgui 靠 `tool_call_id` 匹配自动清卡。

---

## 修复:abort 后无法切换模型(流式 LLM 不可中断)

### 问题
abort 只中断前端 fetch(UI 立即变 idle),但后端 `_callLLM` 的流式循环
(`AgentRuntime._callLLM`)在 delta 之间不检查 abort 事件,当前这轮 LLM 响应会
跑完才到 checkpoint 退出 → session 锁/`isOwnerBusy` 保持 True → 切模型的
PATCH 被网关 409 拒绝(`changeModelSelection` revert + "Wait for this run
to finish before switching models.")。窗口时长 = 当前这轮响应的剩余时长。

### 修复
- `_callLLM` 增加 `abort_ev` 参数;流式循环每个 delta 检查
  `abort_ev.is_set()`,为真则 `break`(关闭生成器 → 释放 provider HTTP 流)。
  调用方 Checkpoint 2 走既有 `_checkAbort` 干净返回 `"(aborted)"`,锁立即释放。
- 调用点 `_runLoopBound` 传入 `abort_ev`。
- 非流式 `chat()` 路径是单次阻塞调用,天然不可中断(webgui 走流式,已覆盖)。

### 测试
- `tests/test_chat.py` 新增 `test_abort_interrupts_streaming_llm`:慢速流式
  mock(50 个 delta)产出中 abort → 断言 run 快速返回 `"(aborted)"`、消费的
  delta 远少于 50、耗时 < 1s。
- 附带修正 `tests/test_ui_config.py` 的过时断言(KaTeX 已懒加载,不再静态
  link `katex.css`)。
- 全量 `pytest` 592 passed。

---

## Shuiyuan 帖子图片提取(extract_shuiyuan_images)

### 目标
从水源帖子里提取图片并存为附件,接上已有的 OCR / 多模态 / 预览管线。

### 改动
- `agent/attachments/Attachment.py`:新增 `SOURCE_FORUM_IMAGE = "shuiyuan_image"` 溯源标签。
- `agent/integrations/shuiyuan/ShuiyuanClient.py`:新增 `download(url) -> bytes`
  (二进制下载;**仅同站 URL 带 User-Api-Key**,外站匿名下载防 API key 泄露;
  compatibleProxyEnvironment + 401/429 包装)。
- `agent/integrations/shuiyuan/ExtractShuiyuanImagesTool.py`(新):
  - `_extractImageUrls`:解析 `cooked` HTML 的 `<img src>` + `raw` markdown 的 `![..](url)`,去重
  - `_sniffMime`:魔数嗅探 PNG/JPEG/GIF/WebP/SVG
  - `execute`:readTopic → 提取 URL → download → `AttachmentService.createAttachment`
    (`source=SOURCE_FORUM_IMAGE`,`original_path=url`)→ 返回 attachment 列表
  - 有界(`max_images`,默认 5)、尽力而为(单个下载/存储失败跳过)
- `app/runtime/__init__.py`:`_registerShuiyuan` 注册 `ExtractShuiyuanImagesTool(client, _attachment_index)`。
- `AgentRuntime.py`:加入 `CHAT_ALLOWED_TOOL_NAMES`(chat 可用,workspace-free)。

### 验证
- `tests/test_shuiyuan_images.py` 6 项(URL 解析去重、魔数嗅探、端到端存取、
  max_images 上限、下载失败尽力而为、无图报错)。
- shuiyuan 回归 99 passed。

---

## 修复:secure-uploads 图片提取失败 + emoji/头像噪声

### 问题(实测定位)
水源论坛启用 Discourse secure uploads,帖子内容图的 URL 形如
`/secure-uploads/original/...`,API 返回的 cooked 里**不带签名**。直接下载返回
302 → 但 `ShuiyuanClient.download` 的 `httpx.get` 默认 `follow_redirects=False`,
拿到的是 302 空 body → 内容图被跳过。同时 `_extractImageUrls` 把 cooked 里的
**emoji**(`/images/emoji/`)和**头像**(`/user_avatar/`)也当图片,污染结果。

### 修复
- `ShuiyuanClient.download`:加 `follow_redirects=True` —— secure-uploads 的 302
  会重定向到论坛自己的存储 CDN(S3 presigned URL),跟随后拿到真实图片
  (实测 58KB 有效 JPEG)。
- `ExtractShuiyuanImagesTool._extractImageUrls`:排除 `/images/emoji/` 与
  `/user_avatar/`,只保留内容上传图。

### 验证
- 实测:secure-uploads URL + `follow_redirects=True` → 200、58KB、JPEG 魔数正确。
- `test_shuiyuan.py` 新增 `test_download_follows_redirects_and_scopes_auth`
  (断言 follow_redirects=True 且外站不带 User-Api-Key);
  `test_shuiyuan_images.py` 新增 `test_emoji_and_avatar_are_filtered`。
- shuiyuan 回归 101 passed。

---

## 权限架构:write 拆分为 workspace_write / external_write + require_confirm

### 动机
原 `write` 把"本地工作区写"和"外部系统写"混在一起:编辑文件(可逆、沙箱内)
与发帖/交作业(不可逆、对外可见、影响成绩)用同一套权限语义;且 write 一律
session-only,导致无需工作区的外部写也无法进 chat。

### 改动
- `ToolDefinition.py`:新增 `SAFETY_WORKSPACE_WRITE = "workspace_write"`、
  `SAFETY_EXTERNAL_WRITE = "external_write"`(移除 `SAFETY_WRITE`);新增
  `require_confirm: bool` 字段 + `requireConfirm` 属性;contexts 推断:
  read_only/external_write → {session, chat},workspace_write/shell → {session}。
- `ApprovalManager.py`:`decide(..., require_confirm=False)` 透传到
  `_autoDecision`;`full` 模式对 external_write+require_confirm 仍提示(不静默
  放行);`accept_edits` 只自动批准 workspace_write(不自动批外部写)。
- `AgentRuntime._executeWithApproval`:把 `tool.definition.requireConfirm` 传进
  `am.decide`。
- 工具迁移:
  - workspace_write:create/overwrite/edit_file、copy_attachment_to_workspace、
    canvas_download_file
  - external_write:shuiyuan like/react/create_topic/reply(create/reply
    require_confirm=True)、canvas_submit_assignment(require_confirm=True)、
    canvas_upload_submission_file(require_confirm=True + 显式 contexts={session},
    因需读工作区文件)
- 效果:shuiyuan 写工具进 chat(带审批),chat 可发帖;高后果外部写即使 full
  模式也保留确认。

### 验证
- 全量 pytest 602 passed。
- 新增测试:accept_edits 不自动批 external_write、full 模式对
  external_write+require_confirm 仍提示;shuiyuan 写工具 safety/requireConfirm
  断言。

---

## Vision 门控:禁止不支持 vision 的模型在对话中新增图片(fix/multimodal 分支)

### 背景
聊天路径此前没有任何 `capabilities.vision` 门控:默认模型
`deepseek-v4-flash-260731` 声明 `vision: false`,但新上传的图片仍会被绑定、
水合并进入发给它的 JSON message;模型返回的生成图片(M3)也被无条件持久化。

### 需求(用户确认)
1. 切换到不支持多模态的模型时,**已有(历史)图片保留**、允许 API 报错 —— 不剥离。
2. **禁止不支持的模型新增图片**:输入侧新上传不进 JSON message;输出侧生成图片
   不持久化、不加入对话。
3. **给模型反馈错误**:错误说明写入对话文本(模型下一轮输入可见),不额外多调 LLM。
4. 仅通过模型 settings 的 `capabilities.vision` 判断(与 webgui Settings 对话框
   Vision 勾选同一来源,经 `PUT /config/models` 热重载)。

### 实现(`agent/runtime/AgentRuntime.py`)
- 新增 `_visionSupportedFor(session)`(绑定阶段):`session.modelSelection or
  catalog.defaultSelection` → `catalog.resolve(selection).config.capabilities.vision`;
  无 catalog 或 resolve 异常时返回 True(宽松)。
- 新增 `_visionSupported()`(循环内):镜像 tools 门控,读 `currentContext()` 的
  `capabilities.vision`。
- 输入侧 `_appendUserMessage`:存在未绑定图片且模型不支持 vision 时,不绑定
  (`image_ids = []` → 本轮不水合 → JSON message 无图片块),并在用户消息文本追加
  提示 `[N 张图片附件因当前模型不支持视觉输入,未包含在本次请求中…]`。历史已绑定
  图片不受影响;附件不删除,换回 vision 模型后自动补绑。
- 输出侧 `_runLoopBound`(M3 持久化处):模型不支持 vision 时丢弃生成图片(不持久化、
  不发 ImageEvent),并把提示追加进 assistant 轮次自身文本(`[模型返回了 N 张图片,
  但当前模型不支持图像输出,已丢弃…]`)——不新增 user 消息,避免破坏 Anthropic
  连续同角色消息约束。

### 关键取舍
- 不做 Adapter 层剥离:历史图片必须保留并发送(允许 provider 报错),剥离会违反需求 1。
- 提示写入助手轮次文本而非独立消息:`AnthropicAdapter` 不合并连续 user 消息,独立
  插入会在 tool_result 后产生连续 user 消息被 API 拒绝。

### 验证
- 新增 `tests/test_vision_gate.py`:输入门控(vision:false 不绑定+提示 / vision:true
  正常绑定)、输出门控(vision:false 不持久化+提示 / vision:true 持久化无提示)、
  历史图片保留(非 vision 模型仍收到已水合的历史图片块)、helper 边界(无 catalog /
  resolve 异常 → True)。
- 全量 pytest 610 passed(602 基线 + 8 新增)。
- `graphify update .` 已刷新(5470 nodes)。

---

## 非 vision 模型:工具/上传都不得把图片加入对话,报错统一为 tool result(fix/multimodal 分支)

### 背景
上一轮输入/输出门控已就位,但仍有缺口:模型可**通过工具调用**把图片加入对话
(全仓库唯一路径 `extract_shuiyuan_images`,read_only、session+chat);输入门控的
"图片已跳过"提示是追加到用户消息文本,与工具拒绝路径不统一。

### 需求(用户确认)
1. 非 vision 模型下,**工具路径**添加图片必须被拒绝并返回 ToolResult 错误
   (仅限非 vision;vision 模型保留提取图片能力)。
2. 输入门控的**跳过提示统一为 tool result**:不再改写用户消息文本,而是注入合成
   `tool_use + tool_result` 错误对,与工具拒绝路径统一。
3. 继续只读 settings 的 `capabilities.vision`。

### 实现
- `agent/tools/ToolDefinition.py`:新增 `adds_images: bool = False` 构造参数 +
  `addsImages` property(镜像 `require_confirm` 模式)。
- `agent/integrations/shuiyuan/ExtractShuiyuanImagesTool.py`:`definition` 加
  `adds_images=True`。
- `agent/runtime/AgentRuntime.py`:
  - `_executeWithApproval`(L1143):取到 tool 后、审批前,若
    `not _visionSupported() and tool.definition.addsImages` → 返回 ToolResult 错误
    ("当前模型不支持视觉输入,无法通过该工具把图片加入对话…")。执行前拒绝 → 不产生
    任何 attachment;错误经循环下一轮喂回模型。
  - `_appendUserMessage`:非 vision 下跳过图片时,不再改 `user_message` 文本,改为注入
    合成对:`ToolCallMessage(tool_name="upload_attachment", 合成 call_id)` +
    `ToolResultMessage(is_error=True, result="N 张图片附件因当前模型不支持视觉输入…")`。
    wire 安全:user(正文)→ assistant(tool_use) → user(tool_result) 交替合法,
    与真实工具调用同轮共存无冲突。新增 `from uuid import uuid4`。

### 关键取舍
- 合成 tool 对而非纯文本:模型以 tool result 形式收到错误,与工具拒绝路径统一;
  Anthropic/OpenAI 都要求 tool_use/tool_result 配对,合成对满足。
- 输出侧生成图片丢弃仍用 assistant 文本提示(那是模型输出而非用户上传,不在本次范围)。
- HTTP 上传失败仍走 webgui flash,不写会话(不在本次范围)。

### 验证
- `tests/test_vision_gate.py` 扩至 14 个:adds_images 标记默认值 + extract_shuiyuan_images
  为 True;工具拒绝(非 vision:isError、不执行、无附件)/ 放行(vision:执行+附件)/
  无 catalog 宽松;输入跳过为合成 tool 对(用户文本不再改写、ToolCallMessage+
  ToolResultMessage 匹配、isError);Anthropic wire 序列化(角色交替、tool_use/
  tool_result 配对、错误文本在 result 中)。
- 全量 pytest 616 passed(610 基线 + 6 新增)。
- `graphify update .` 已刷新。

---

## 非 vision 模型的系统提示前置约束(fix/multimodal 分支)

### 背景
已实现图片不进入非 vision 模型的输入/输出/工具路径。本次补充:非 vision 模型应在
系统提示**最前面**获得一条简短约束,明确告知"看不到图片、用户要求看/描述图片时要
说明并建议切换多模态模型",避免模型谎称看到了图片。

### 需求(用户确认)
- 约束加在 system_prompt **最前面**。
- **由 agent 层处理**,不写入 `config/system_prompt.md`(保持用户可编辑文件不被污染)。

### 实现
- `agent/context/ContextBuilder.py`:新增模块常量 `VISION_CONSTRAINT`(简短中文约束),
  存放在 agent 层。`build()` 签名不变。
- `agent/runtime/AgentRuntime.py`:`_runLoopBound` 在 `_callLLM` 前,若
  `not self._visionSupported()` 则 `final_messages.insert(0, SystemMessage(VISION_CONSTRAINT))`。
  - **不改成 build() 参数**:`build()` 被测试中的鸭子类型 mock 直接调用
    (`build(context, include_skills=True)`),加参数会让 mock 抛 TypeError 导致
    流式/挂起类测试卡死(实测 test_chat 的 abort 流式测试挂起)。运行期在消息列表
    头部插入零侵入、且无共享可变状态(跨会话并发安全)。
  - 插入点在 `boundToolResults` 之后、`_callLLM` 之前:主线与压缩重建路径都汇聚于此,
    单点覆盖;`compactIfNeeded` 用到的早期消息列表不含约束(压缩无需感知)。

### 验证
- `tests/test_vision_gate.py`:`SystemPromptVisionConstraintTest` —— 非 vision 模型
  run 后 mock LLM 收到的首个消息为 `VISION_CONSTRAINT` 的 SystemMessage;vision 模型
  无该约束。
- 全量 pytest 618 passed(616 基线 + 2 新增)。
- `graphify update .` 已刷新。

## SJTU 校园网站只读接入(websites.md 落地)

### 背景
`prompts/sjtu/websites.md` 已把 SJTU 网站的认证机制、端点、响应 schema 实测并文档化。
本次落地为 sjtuclaw 集成。用户定方向:**只读工具面**;**agent 与认证完全解耦**
(agent 只调读取工具,认证失败 → 工具报错含"设置→认证"指引,无 auth_status 工具);
**零 Playwright、零 webserver→Qt 桥**(认证 = Settings 认证栏 + Qt 被动 cookie 捕获);
**双 harness 全暴露**;**share.dyweb 暂不实现**;my.sjtu 仅 stub + 文档延后。

### 新增文件
- `agent/integrations/sjtu/`:`SjtuConfig.py`(config/sjtu.json 凭证注册表 + hasX)、
  `JCourseClient.py`(course.sjtu.plus Bearer 只读)、`JwxtClient.py`(教务课表/成绩,
  隐藏字段两步)、`IcourseClient.py`(MOOC warm-up+RPC+DDL 提取)、`MysjtuBridge.py`
  (门户 Phase 1 stub)、`CaptureRecipes.py`(认证捕获配方,声明式数据)、`__init__.py`。
- `agent/tools/`:`AsyncJCourseToolset.py`/`AsyncJwxtToolset.py`/`AsyncIcourseToolset.py`/
  `AsyncMysjtuToolset.py`(per-site FunctionToolset)+ `AsyncSjtuToolset.py`(伞形工厂)。
- `gateway/AuthRouter.py`:`/auth/sjtu/status|{site}/begin|jcourse`(纯 HTTP,无 Qt)。
- `app/webgui/SJTUAuthCapture.py`:Qt 被动 cookie 捕获(完成 URL 触发 + 累积触发,
  自动返回应用);`app/webgui/__main__.py` 挂接。
- `app/webgui/app.jsx`:Settings 新增**认证**栏(`AuthTab`,iframe 优先 + 整页回退),
  `auth=complete` 完成后自动重开认证栏 + toast。
- `config/sjtu.example.json`(真实 `config/sjtu.json` 已被 .gitignore 覆盖)。

### 运行时接线
- `agent/runtime/RunDeps.py`:`PydanticRunDeps` 加 4 字段(jcourse/jwxt/icourse/mysjtu)。
- `agent/runtime/ConversationRunner.py`:`__init__` 加 4 参数;装配
  `buildAsyncSjtuToolsets(...)`,`deferred=owner_type=="session"`。
- `app/runtime/__init__.py`:manifest `"sjtu"`(capabilities `{"sjtu.read"}`)+
  4 client kwargs + 未配置启动提示。
- `gateway/GatewayServer.py`:`CHAT_TOOL_NAMES` 含全部 SJTU 工具(Chat 双闸白名单侧)。

### 关键设计
- **只读硬保障**:无写工具、无 `_authorize(external_write)`、无 `include_writes`;
  只读永不触发审批。守护 grep 验证通过。
- **并发安全**:每 client 内部 `threading.Lock`,公开方法整体持锁、私有助手不重入;
  多步操作原子化(jwxt 两步 / icourse warmUp→RPC);无状态设计;`asyncio.to_thread`
  调用,锁不阻塞事件循环;跨 run 由锁串行。
- **认证生命周期**:捕获(Settings 嵌入浏览器)→ 校验 → 存 config → 运行时每次调用
  会话健康检查(jwxt "jAccount" 文本 / icourse warm-up STUDY_INFO)→ 过期抛可操作错误。
- **无桥机制**:Qt 壳启动即装被动监听(cookieAdded 累积 + urlChanged 完成 URL),
  非桥;后端全程纯 HTTP;webgui profile 开 ThirdPartyCookiesEnabled(iframe 场景)。

### 测试
- 新增 `tests/test_sjtu_config.py`(9)、`tests/test_jcourse.py`(8,含 16 线程并发冒烟)、
  `tests/test_jwxt.py`(7)、`tests/test_icourse.py`(7)、`tests/test_sjtu_toolsets.py`
  (12,含只读动词守护 + Chat 白名单断言)、`tests/test_auth_router.py`(10,含捕获
  完整性启发)。
- 全量 unittest **677 passed**(625 基线 + 52 新增),无回归。

### 注意事项
- jwxt/icourse cookie 短命 → 每次调用过期检测,错误含"设置→认证"指引,不静默失败。
- 认证仅桌面模式;webserver-only 用户只能手改 config(如 jcourse key)。
- my.sjtu 真实浏览 = Phase 2 桌面浏览器桥(与捕获机制共用 QWebEngineView),本期 stub。
- share.dyweb 暂不实现,机制已记录于 websites.md,后续按需接入。

---

## Web Search Tool(prompts/WebSearch.md 落地)— 2026-09-06

### 做了什么
按 `prompts/WebSearch.md` 实现联网搜索工具 `web_search`:普通 tool,不改动
agent loop/context/approval/persistence;Tavily 为默认 provider,经
`SearchProvider` 抽象 + factory 支持后续 Brave/Serper/Bing 切换。

### 新增文件
- `agent/integrations/search/`:`SearchConfig.py`(config/search.json 加载,
  缺失→禁用,畸形→SearchConfigError)、`SearchProvider.py`(SearchResult/
  SearchError/抽象接口)、`SearchFactory.py`(provider 工厂)、
  `TavilyClient.py`(Bearer key POST /search + 10min TTL 缓存)、
  `SearchCache.py`、`SearchParser.py`(编号可引用 Observation + 错误
  Observation)、`__init__.py`
- `agent/tools/AsyncWebSearchToolset.py`:`buildAsyncWebSearchToolset()` →
  `web_search(query, max_results=5, time_range=None, language=None)`
- `config/search.example.json`(本地 `config/search.json` 已 gitignore)
- `tests/test_web_search.py`(25 例)、`doc/architecture-websearch.md`、
  `doc/api-reference-websearch.md`

### 修改文件
- `agent/runtime/RunDeps.py`:+`web_search_client`
- `agent/runtime/ConversationRunner.py`:+`web_search_client` 参数/属性/deps
  传递;装配处注册 toolset(**Chat eager,Session defer_loading**)
- `gateway/GatewayServer.py`:`CHAT_TOOL_NAMES` +`"web_search"`
- `app/runtime/__init__.py`:载入配置 → factory 建 client → 传 runner;
  未配置启动提示;`IntegrationManifest(name="web_search")`

### 行为要点
- 观察格式:`Search Results (query="...", N results)` + `[i] 标题 / URL /
  摘要`,支持 `[1]` 引用;provider JSON 不直接给模型
- 错误即 Observation:`Authentication Failed`(401/403)、`Search Timeout`、
  `Search Failed`(网络/≥400/非 JSON/非法参数);agent 不崩溃
- 10 分钟 TTL 缓存(键含 query/max_results/time_range/language);命中不访问网络
- `language` 为可移植接口参数,Tavily 自动检测故不下发
- Chat 双闸:runner eager 注册 + `CHAT_TOOL_NAMES` 白名单;Session 经
  `ToolSearch(strategy="keywords")` 按需发现(defer_loading=True)

### 注意事项
- 需在 `config/search.json` 填入真实 Tavily key 才会启用(空 key = 工具不注册,
  启动有提示);key 永不提交(gitignore)
- 搜索是只读外部读取,不触发 approval(与其它只读工具一致)
- 服务器已在 8000 端口重启验证启动正常

### 追加:Brave provider(2026-09-06 同日)
- 新增 `agent/integrations/search/BraveClient.py`:`GET /res/v1/web/search`
  (`X-Subscription-Token` 头);`time_range`→`freshness`(pd/pw/pm/py)、
  `language`→`search_lang`、`max_results`→`count`(≤20);429 限流→
  `Search Failed` 提示;摘要剥离 `<strong>` 高亮;同样带 10min TTL 缓存。
- `SearchConfig.base_url` 默认改为 `""` = 使用所选 provider 的默认端点
  (factory 解析);`SearchFactory` 注册 `brave`。
- 配置切换:`config/search.json` 里 `"provider": "brave"` + Brave 订阅 token
  放 `api_key` 即可,tool/runner/白名单零改动。
- 测试:`tests/test_web_search.py` 32 例全过(新增 brave 解析/转发/401/429/
  超时/缓存 + factory brave 用例);全量测试 OK。

## 2026-09-06 晚:SJTU jwxt 捕获修复(多层故障全排)

背景:jwxt 登录成功但 `config/sjtu.json` 始终不写入("Not configured")。
逐层定位并修复,全部实测验证:

- **Qt 5 API 残留致监听器从未安装**:`WebAttribute.ThirdPartyCookiesEnabled`
  (Qt 6.4 已移除)在 `SJTUAuthCapture._install` 抛 AttributeError,被
  `__main__.py` 的 `except: pass` 静默吞掉 → 捕获 0 工作。改为 stderr 打印;
  删除该失效属性(第三方 cookie 策略 Qt 6 无 API,iframe 登录实测无法保持
  会话 → 文案改为推荐全页)。
- **捕获实例被 GC**:`SJTUAuthCapture(...)` 创建后未持引用,PyQt 信号对普通
  Python 对象只持弱引用 → 连接随 GC 静默消失。`DesktopApp` 现持有
  `self._auth_capture`。
- **min_cookies=3 不可达**:实测 i.sjtu.edu.cn 全生命周期只有 `keepalive` +
  `JSESSIONID` 两个 cookie(jAccount SSO cookie 落在 jaccount 域),且登录
  前后形态相同 → 阈值改为 2,并新增**服务端探针判别登录态**:
  `JwxtClient.probeJwxtSession(cookies)`(未登录 GET `/` 会 302 到
  `xtgl/login_slogin.html`);`CaptureRecipe` 新增 `probe` 字段,保存前必须
  通过 → pre-auth cookie 不再误存/误跳回。`_maybeReturnToApp` 仅在保存成功
  后调用。
- **Qt 6 cookie API 全面替换**:`cookie.name()` 返回 QByteArray(曾作为 dict
  键泄漏到 config/探针)→ 统一 str 解码;`QWebEngineCookieStore.allCookies()`
  在 Qt 6 不存在 → 快照改为从累积字典构建。
- **持久化与自愈**:Qt 6 默认 profile 是 off-the-record(纯内存,这是"磁盘
  无任何痕迹"误判的根因)→ 桌面壳改用命名持久 profile(`QWebEngineProfile(
  "sjtuclaw")` + `ForcePersistentCookies`,会话 cookie 落盘,应用名设为
  SJTUClaw);Qt 6.4 `loadAllCookies()` 对本 run 未重新下发的持久 cookie 是
  no-op(实测 11 次 0 事件)→ 首屏加载后直接读 profile 的 Chromium cookie 库
  (SQLite,`value` 明文列,临时副本绕锁)播种累积器 + 探针 → **重启免登录
  自动重新捕获**(实测 boot 自动写入 config,status=Configured+Valid)。
- **逃生门**:桌面壳新增"导航"菜单 → "返回 SJTUClaw(并保存已登录凭证)"
  (Ctrl+Home),导航到 `auth=complete&site=auto` 触发收尾快照(播种 + 探针 +
  保存),全页登录不再有困死风险。
- **gateway**:`/auth/sjtu/status?probe=1` 补上 jwxt 探活(`_probeJwxt`)。
- **webgui**:`validity()` 未配置站点不再显示 "· Invalid/expired";认证栏目
  文案改为推荐 "Open in full page" 并说明 iframe 限制;重新构建 bundle。
- **诊断教训**:nohup 下 stdout 块缓冲会让 print 丢失/延迟 → 捕获路径日志
  全部走 stderr(`_log`);cookie 事件逐条打印名字(不含值)。
- 测试:test_jwxt 新增 ProbeJwxtSessionTests 5 例(登录/302/错误/空 cookie);
  test_auth_router 更新阈值用例 + recipe.probe 接线 + _saveSession 探针门控 +
  status jwxt probe;webgui 全过;全量 suite OK。
- 遗留:icourse 尚未登录捕获(my_sjtu Phase 2 桥仍延后)。

### 追加:独立登录窗口(同日晚些)
"Open in full page" 会劫持整个主界面、菜单栏逃生门不美观 → 改为**独立登录窗口**:
- `gateway/AuthRouter.begin` 新增 `login_opener`(迟绑定 getter,经
  `app.runtime.setSjtuLoginOpener` 注册,模式同 `sjtu_reloader`);有 opener 时
  调用并在响应标 `dialog:true` → webgui AuthTab 桌面模式跳过 iframe,提示
  "登录窗口已打开"("Open in full page" 保留为回退)。
- `app/webgui/__main__.py`:新增 `SJTULoginDialog`(QDialog + 共享持久 profile 的
  QWebEngineView,first-party 登录 cookie 必然生效);`DesktopApp.loginRequested`
  信号(gateway 线程 → 主线程安全投递);捕获 `onSaved(site)` → 自动关窗 + 主视图
  导航 `auth=complete&site=<site>` 刷新状态;**菜单栏/删除**(主界面不再被导航走)。
- `SJTUAuthCapture` 新增 `onSaved` 回调(保存成功才触发;探针失败不关窗)。
- 测试:AuthRouter begin 的 opener 触发/无 opener/回调异常 3 例 +
  `onSaved` 成功触发/失败不触发 2 例;webgui 22 例;全量 OK。启动自愈实测
  走通完整闭环(自愈保存 → onSaved → 自动关窗/刷新)。

### 失败 turn 持久化:用户消息与错误信息落库(2026-09-21)
此前 run 抛错(如 API key 401)只把错误写进 runs 表,会话历史零落库 →
webgui 刷新/切走再切回后错误卡与用户消息全部消失,只能重发重试。改为
**失败的 turn 一等公民化**:
- **Messages** 新增 `ErrorMessage`(`_type: "error"`,role=assistant):
  系统生成的失败通知,与触发它的 UserMessage 一起追加进会话。
- **HistoryCodec** 双向投影:`ErrorMessage` → assistant 侧
  `TextPart(⟦error⟧ + content)`(前缀常量 `ERROR_MESSAGE_PREFIX`);
  投影回 legacy 时按前缀还原类型。选择 assistant 侧投影的原因:
  ① 保持 user/assistant 交替(Anthropic wire 拒绝连续 user 消息,
  失败 turn 若只存 user 会让下一次请求 400);② 下次成功 run 的
  `_persistHistory` 全量替换天然保留错误卡(它就是普通 pydantic 消息,
  无需合并逻辑);③ 压缩/仓库序列化复用现有通路。模型会在下轮看到
  前缀标记的错误文本,顺带获得"上次尝试失败"的上下文。
- **ConversationRunner**:`except Exception` 路径新增 `_persistFailedTurn`
  (追加 UserMessage(含本次绑定的新图片 attachment_ids,复用
  _promptWithAttachments 的 bound 集合逻辑)+ ErrorMessage → `_save`)。
  持久化失败只打 stderr,不吞原始异常;finishRun 语义不变。
  部分输出(tool calls 等)仍不落库,与 cancel 路径契约一致。
- **gateway/SessionRouter.serializeMessage**:`error` 类型直通 UI。
- **webgui**:SSE error 事件标记 `serverPersistedError`;finally 里仅
  网络层失败(请求未到 runner)才在 refresh 后重插错误卡,避免与
  服务端历史中的错误卡重复。
- 已知取舍:① 助手若恰好输出 `⟦error⟧ ` 开头的正文会被误判为错误卡
  (仅显示形态受影响,内容无损,前缀字符刻意生僻);② deferred 阶段
  (审批/ask 等待中)的异常仍只落 user+error,中间 tool call 记录丢弃
  (与旧行为一致,旧行为是全丢)。
- 测试:新增 tests/test_error_message_codec.py 5 例(往返、交替投影、
  跨轮保留、误判防护、serializeMessage);test_pydantic_runner 新增
  失败持久化 1 例(_ExplodingModel 模拟 401 + 二次成功 run 保留错误卡);
  全量 suite 735 例 OK;bundle 重建并 check 同步。

### 水源工具收敛:合并文化词典、删除 legacy 工具路径(2026-09-21)
两处清理,无功能变化:
- **合并 `read_shuiyuan_culture`**:原 `AsyncShuiyuanCultureToolset.py`(单工具
  独立工具集)整体并入 `AsyncShuiyuanToolset.py` —— `readShuiyuanCulture`、
  `_sections` 与路径/截断常量上移为模块级,工具以 `tool_plain` 常驻
  `buildAsyncShuiyuanToolset` 末尾(不依赖 client,但随工具集一起只在已配置
  水源时注册)。删除独立文件与 `ConversationRunner` 里的单独注册分支;
  工具名不变,`GatewayServer` 白名单与 `test_pydantic_runner` 的断言无需改。
- **删除 legacy 工具类**:`agent/integrations/shuiyuan/ShuiyuanTools.py` 9 个
  旧 `Tool` 类(Search/CheckReplies/ReadTopic/ReadPosts/GetUser/Like/React/
  CreateTopic/Reply)无任何运行时引用(runner 走 async 工具集,深搜 workflow
  直用 client,AgentRuntime 只引用工具名字符串),直接删除;CanvasTools
  docstring 与 doc/architecture-canvas.md 的 cross-reference 一并清除。
- 测试:`ShuiyuanToolsTest`(46 例)随 legacy 路径删除;`DiceInjectionTest`
  5 例迁移到 async 侧的 `_inject_dice`(语义相同:`username=` 参数);
  文化词典 3 例并入 test_shuiyuan.py(含合并后工具集暴露断言),
  test_shuiyuan_culture.py 删除。全量 suite 689 例 OK(净减 legacy 46 例),
  关键入口 import 冒烟(runner/toolset/canvas/gateway/webgui 壳)全过。

### get_shuiyuan_user 扩展:可选头像下载(2026-09-21)
- **配置**:`ShuiyuanConfig` 新增 `avatar_size: int = 240`
  (config/shuiyuan.json 可调;缺失/非法值回退 240;save 往返包含该字段)。
- **client**:`ShuiyuanClient` 存住 config 引用,新增 `avatarSize` 属性与
  `avatarUrl(template, size)` —— 按 Discourse 官方方式替换 `{size}` 占位符,
  相对路径 `urljoin` 到论坛站点,CDN 绝对 URL 原样透传。
- **工具**:`get_shuiyuan_user(ctx, username, enabled=False, size=0)`。
  默认行为与之前完全一致(零额外请求);`enabled=True` 时读取
  `data["user"]["avatar_template"]` → `avatarUrl` → 复用 `client.download`
  (同站带 key/跨站匿名/跟随重定向)→ `createAttachment`
  (`source=shuiyuan_avatar`,session_id=owner_id)→ 返回 profile JSON 附加
  `avatar` 载荷(attachment_id/filename/mime_type/size/url)。
  `size=0` 表示用配置默认;钳制 8-1000 统一收在助手 `downloadShuiyuanAvatar`
  (模块级、显式入参、可直测)。
- **取舍**:工具侧不做视觉能力门控(工具拿不到 catalog 能力);非多模态
  模型上 enabled=True 会照常入库,由 runner 既有机制在下一轮 prompt 注入
  "当前模型不支持视觉输入,N 个图片附件未包含在请求中" 说明,头像随后经
  未绑定图片注入路径变为 BinaryContent。
- 附件来源常量 `SOURCE_FORUM_AVATAR`;工具名不变 → GatewayServer 白名单、
  deferred 策略、既有断言零改动。
- 测试:test_shuiyuan 新增 7 例(avatar_size 缺省/非法/往返;avatarSize;
  avatarUrl 相对拼接/绝对 CDN;下载入库断言 session/source/filename/mime;
  size 回退+钳制;缺 avatar_template 报 ToolFailed)。全量 696 例 OK。

### 修复头像读取路径的误导文案与注册空窗(2026-09-21)
诊断:头像入库后,"呈现元信息 → BinaryContent 注入"这条正道没问题,但三处
残留会把模型引向 Chat 上不存在的工具:
- **read_attachment 图片分支**(`AsyncAttachmentToolset.py`):对 image/* 曾
  返回 "Use copy_attachment_to_workspace ... then read_file" —— 这两个工具
  均为 Session-only,Chat 上调用必失败,且任何 harness 下该路径也拿不到像素。
  改为提示"图片将随对话注入,视觉模型直接查看,无需再读";普通二进制分支
  保留 workspace 指引(Session 上仍自洽)。
- **附件呈现与 manifest 文案**(`ContextBuilder.py`):`_attachmentPresentation`
  对图片必然走"未内联"分支并指路 read_attachment;每轮重建的 [Attachments]
  manifest 同样对图片写"调用 read_attachment 读取内容"。两者均对 image/*
  改为"像素随消息自动注入,多模态模型直接查看,无需读取";文本/二进制分支
  不变。
- **注册空窗**(`ConversationRunner.py`):附件工具集原以
  `bool(attachment_service.list(owner))` 门控 —— 第 1 轮零附件时
  read_attachment 不注册,模型当轮下载头像后无法配对调用。改为
  service 存在即注册(`attachments_ready`);GatewayServer 的 CHAT_TOOL_NAMES
  本就含 read_attachment,webgui chat 首轮即生效。
- 测试 +4:test_pydantic_runner 新增 chat 首轮注册断言与
  AttachmentToolImageNoteTest 2 例(经 toolset.tools[name].function 直调闭包:
  图片不指 workspace、普通二进制保留指引);test_file_attachment 新增
  图片呈现+manifest 不含 read_attachment 且含"自动注入"断言。
  全量 700 例 OK。

### 工具结果截断上限进配置 + 用户工具拆分(2026-09-22)
背景:"test" chat 实测暴露头像 attachment_id 被 `_truncate` 8000 字符
尾部截断吃掉,模型改猜论坛 upload id 连续两次 read_attachment 失败。
- **截断上限进运行时配置**:`config/runtime.json` 新增
  `max_tool_result_chars`(默认 8000,≥256,RuntimeConfig 校验 + reload);
  `PydanticRunDeps.tool_result_char_limit` 由 runner 从
  `runtime_config.maxToolResultChars` 注入;AsyncShuiyuanToolset 全部
  13 处 `_truncate` 调用点改传 `_charLimit(ctx)`(deps 缺省时回退模块常量)。
  分层语义:字符级上限在工具层(token 级预算
  max_tool_result_context_tokens 在上下文层),未来其他工具集可复用。
- **webgui**:RuntimeTab 新增 "Tool Result Truncate Limit" 数值字段
  (RUNTIME_NUMERIC_RULES + draft 默认 + hint),经既有
  GET/PUT /config/runtime 读写;bundle 重建并 check 同步。
- **用户工具拆分**(替代 enabled 开关方案,根治截断吃关键载荷):
  - `get_shuiyuan_user_info(username)`:纯 profile 查询,无附件交互;
  - `get_shuiyuan_user_avatar(username, template="", size=0)`:独立头像
    工具,归入 include_images 门控;`template` 可传 profile/post JSON 里的
    avatar_template 跳过 /users 查询;返回固定小载荷
    `{avatar:{attachment_id,filename,mime_type,size,url}, note:"…自动注入…无需调用 read_attachment"}`,
    结构性不可能被截断;`downloadShuiyuanAvatar` 签名 data=→template=。
  - GatewayServer CHAT_TOOL_NAMES 同步(info/avatar 替换旧名,均只读)。
- 测试:test_runtime_config_shell 新增 RuntimeToolResultCharsTest 4 例
  (缺省/自定义/低于下限/非整数);test_shuiyuan 更新 helper 签名 3 例 +
  新增 ShuiyuanAsyncToolTest 4 例(search 按 deps limit 截断/默认不截/
  avatar 小载荷含 note/template 捷径免 getUser)+ 拆分暴露断言 1 例
  (info/avatar 进出 include_images)。全量 709 例 OK;webgui 测试 0 失败。

### reply_shuiyuan 支持携带图片(2026-09-22)
为后续接入外部生图服务(如 ComfyUI,websocket 属其内部通道,字节先落附件库)
铺路 —— 回复工具只认 attachment_id,与传输/生成来源解耦:
- **client**:`ShuiyuanClient.uploadImage(content, filename, mime_type)` —
  multipart POST /uploads.json(`files=`,`type=composer`),401/429/代理环境
  与既有方法同模式;响应缺 `short_url` 报 ShuiyuanApiError。
- **工具**:`reply_shuiyuan` 新增 `attachment_ids: list[str] = []`(上限 4,
  超出 ToolFailed):逐个 `service.get` → 校验 `image/*` → `loadContent` →
  `uploadImage` → `![filename](short_url)` 追加到 raw(签名仍自动尾随);
  上传全部发生在审批(`_authorize` args 含 attachment_ids)之后;发帖复用
  `client.reply`(replyTarget 楼层跟帖不变);返回小载荷
  `{post, images, uploads:[{attachment_id,filename,short_url}]}`。
  不带图时行为与原来完全一致。图片字节来源为附件库(Chat/Session 一致:
  用户上传、论坛抽图、头像、未来的模型生成图统一按 attachment_id 引用)。
- 测试 +8:test_shuiyuan client 3 例(multipart 参数/401/缺 short_url),
  闭包 5 例(带 2 图断言 upload 次数与 raw markdown、不带图不变、非图片
  拒绝、附件缺失拒绝、超 4 张拒绝)。全量 717 例 OK。

### 头像工具改为当轮直接可见(2026-09-22)
- `get_shuiyuan_user_avatar` 返回 `ToolReturn(return_value=<载荷JSON>,
  content=[BinaryContent(image)])` —— 视觉模型在**同一轮**的工具结果里即可
  看到头像,不再需要等用户下一条消息;`return_value` 仍为小载荷(avatar 字段
  + note),note 文案改为"已随本结果直接注入 + 跨轮保持可见 + attachment_id
  可被 reply_shuiyuan 引用"。
- `downloadShuiyuanAvatar` 返回 `(payload, bytes)` 元组,字节供闭包构造
  BinaryContent;附件库落库逻辑不变(跨轮注入/webgui 预览/回复引用照旧)。
- 机制核实(pydantic-ai 2.32.1):chat-completions 路径会把 ToolReturn 的
  文本留在 tool 消息、BinaryContent 拆成紧跟的 user 消息发出(Responses/
  Anthropic 适配器同样支持),因此对各类 provider 形态都有内建序列化;
  非多模态模型的防护仍按既定方针由部署侧负责(ModelProfile 无图像输入
  能力标志,库内无门控点)。
- 测试:test_shuiyuan avatar 闭包 2 例改为 ToolReturn 断言(return_value
  JSON + content[0] 为 BinaryContent 且字节/mime 匹配),helper 2 例适配
  元组返回。全量 717 例 OK。

### 修复:审批拒绝理由重新送达模型(2026-09-22)
- 用户反馈"拒绝水源回复时填写的理由没有发给 LLM"。定位:webgui 拒绝
  表单与 ApprovalRouter 的 reason 传递均完好,断点在 runner 审批回填处 ——
  `{"approved": False, "reason": …}` 被压成裸 `False`,pydantic-ai 将其规范
  化为 `ToolDenied()` 的通用文案 "The tool call was denied."。该丢失是
  pydanticai 迁移(f8a0045)引入的回归,legacy 时代 CLI 的
  "Reason (optional, shown to claw)" 一直在传。
- 修复:runner 回填处区分拒绝场景 —— 有 reason 时填
  `ToolDenied(message="The user rejected this tool call. Reason: <理由>")`,
  无 reason 仍为 `False`;approve 路径不变。
- 机制说明:denial 经 `DeferredToolResults.approvals` 回到续跑后,pydantic-ai
  把 ToolDenied 消息作为该工具调用的结果内容送入下一跳模型请求(实测无
  RetryPromptPart 中间形态),模型由此读到拒绝理由并可调整行为。
- 测试:test_pydantic_runner 新增 `_RecordingTestModel`(记录每跳请求里的
  retry-prompt / tool-return 文本)+ `test_rejection_reason_reaches_model`
  端到端断言(拒绝 → 理由出现在模型的请求内容中)。全量 718 例 OK。

### 修复:"RetryPromptPart has no attribute 'outcome'" 崩溃(2026-09-22)
- 现象:名为 "error" 的 chat 中 run 失败,错误卡显示该 AttributeError。
  根因:`FunctionToolResultEvent.part` 并不总是 ToolReturnPart —— 工具参数
  校验失败或工具抛 ModelRetry 时是 RetryPromptPart(2.32.1 中它没有 outcome
  字段);runner 事件分支无条件访问 `part.outcome` 直接崩,经失败持久化
  成为错误卡。
- 修复:`ConversationRunner` 的 FunctionToolResultEvent 分支区分两种 part:
  RetryPromptPart → `ToolResultEvent(is_error=True, result=str(part.content))`;
  ToolReturnPart 维持 `outcome != "success"` 判定。webgui 工具链因此能把
  重试提示当工具错误展示,run 不再中断。
- 测试 +1:`test_tool_model_retry_does_not_crash_event_stream`(工具首轮抛
  ModelRetry,断言 run 完成、产生 is_error=True 的 ToolResultEvent 且内容
  含重试提示)。全量 719 例 OK。

### 审批确认窗口渲染待发图片(2026-09-22)
- `reply_shuiyuan` 审批确认窗口现在渲染将要发出的图片缩略图条,用户批准前
  能看到"到底发哪几张图"。后端零改动:审批事件 arguments 已含
  attachment_ids,图片走现成 `GET /attachments/{id}?inline=true`(owner-
  scoped),URL 按 id 直接构造,不依赖前端附件列表状态 —— 同轮刚落库的
  头像/抽图也能显示。
- 纯前端:①lib/context.js 新增 `approvalImageIds(args)` 纯函数(null 安全、
  强制数组、String 化、slice(0,4) 与工具侧上限一致);②ApprovalDetails 加
  ownerType/ownerId props(调用处传 mode/currentId),reply_shuiyuan 分支
  渲染 .ad-images 缩略图条(encodeURIComponent 防 URL 注入,onError 隐藏
  加载失败项优雅退化,点击新标签页看原图);③CSS size policy:固定高 88px
  + object-fit: cover + max-width 132px,横向滚动兜底,审批条高度可预期
  不被图片撑爆。
- 测试:webgui_lib.test.mjs 新增 approvalImageIds 1 例 5 断言;bundle 重建
  同步;webgui 23 例 0 失败。组件渲染本身依赖浏览器环境,现有 node 测试
  不覆盖 JSX,靠构建校验 + 手动验证。

### 接入外部 ComfyUI 生图服务(2026-09-22)
- 形态定案:做成 tool 而非 workflow/MCP。生成是单次原子动作,且必须打通
  附件库链路(落库 → 同轮 BinaryContent 注入 → reply_shuiyuan 携带发帖),
  MCP 工具结果进不了附件库且默认 shell 级审批,workflow 层则与服务端
  graph 编排重复。不做审批门控(生图不对外发布)。
- 通用模板机制:`config/comfyui.json` 每个条目 = 一份 API 格式 workflow
  JSON(ComfyUI 界面"导出(API)"产物)+ 绑定清单(bindings)。工具只认
  标准绑定键(prompt/negative/refs/sampler/latent/output),把参数组映射
  到声明节点,不感知图结构 —— 接新流水线(SDXL/Flux/Qwen)零代码改动。
  refs 绑定支持 input_prefix(Qwen 的 image_1..N)+ mode_switch(有/无
  参考图切换 latent 分支,如 Qwen 图的 ComfySwitchNode);strip_nodes
  剔除纯前端预览节点(如 ImageCompare)。绑定节点/输入名在加载时静态
  校验,错误启动即暴露。
- 新模块:`agent/integrations/comfyui/`(ComfyUIConfig strict 校验,
  缺失=不注册+启动警告;ComfyUITemplate 加载/校验/打补丁,只覆盖提供
  的参数、其余保持模板原值;ComfyUIClient:upload/image→prompt 提交→
  轮询 history 等待→view 下载,400 node_errors 透传给模型自纠,超时
  提示 prompt_id 仍可从 /history 找回;trust_env=False 防本地请求被
  代理劫持)。等待用轮询而非 WebSocket(免新依赖,失败详情在
  history.status 里),WS 进度留作后续。
- 工具:`generate_image`(AsyncComfyUIToolset,读 ctx.deps.comfyui_client)。
  参数带 None=保持模板原值语义;参考图从附件库读取、校验 image/*、
  上传后注入 image_N 槽;seed=-1/缺省客户端随机;结果落附件库
  (新增 SOURCE_DIFFUSION="comfyui_image"),返回 ToolReturn(return_value
  + content=[BinaryContent...]),与 get_shuiyuan_user_avatar 同款契约。
- 装配:RunDeps.comfyui_client、runner 注册(deferred=Session,与
  web_search 同款)、CHAT_TOOL_NAMES 加 generate_image(Chat 直连)、
  app/runtime 集成清单 + 未配置警告。config 两重架构:
  comfyui.example.json 进 Git,comfyui.json 本机(gitignored)。
- 本机配置指向用户导出的 config/qwen-image-edit.json(Qwen-Image-Edit
  2.1 subgraph 展平图,支持 16 参考图槽与编辑/文生图双模式)。
- 测试:tests/test_comfyui.py 33 例 —— 配置(缺失/畸形/未知绑定键/
  必需绑定缺失)、模板(UI 格式拒绝、绑定校验、双模式补丁、参数覆盖
  与模板值保留、参考图超限)、client(httpx 全 mock:上传去重命名、
  400 透传、轮询等待、execution_error、超时保 prompt_id、输出过滤)、
  工具(ToolReturn 契约、SOURCE_DIFFUSION 落库、模式切换、错误路径、
  截断)。全程无真实 ComfyUI 调用。全量 777 例 OK;buildRuntime 启动
  路径经 test_cli_startup/test_generated_images_m3 覆盖。

### 修复 comfyui chat 暴露的两个问题(2026-09-22)
- 参考图注入键名:实机 "comfyui" chat 中带头像参考图的 generate_image 两次
  报 `TextEncodeQwenImage21.execute() got unexpected keyword argument
  'image_1'`。根因:本机 ComfyUI 0.37.0 的 autogrow V3 输入解析把 live 键
  匹配到点号路径 `images.image_N`(finalize_prefix(["images"], "image_1")
  = "images.image_1"),只有点号键才注册 dynamic_paths 并在执行时重组为
  execute(images={...});扁平 image_N 绕过校验但执行层原样透传 → TypeError。
  修复:config/comfyui.json 与 example 的 refs 绑定 input_prefix 改为
  "images.image_"(纯配置,补丁器按前缀拼键,零代码改动);example 描述注明
  原因;mini 模板测试同步改用点号前缀并断言扁平键不再出现。
- 可见性文案:generate_image 与 get_shuiyuan_user_avatar 的 note 原话
  "后续轮次它保持可见"与实现不符 —— 持久化经 historyToLegacyMessages
  丢二进制;实际是同轮注入 + 下一轮 _promptWithAttachments 对未 bound
  附件从附件库重注入一次,再之后仅剩 attachment_id 引用。note 改为准确
  表述;测试断言"下一轮"锚定。全量 777 例 OK。

### read_shuiyuan_topic 直接接受水源链接(2026-09-22)
- 问题:用户粘贴链接(如 /t/topic/467752/1695)后,模型要在三种互斥定位方式
  里猜 URL 尾数的语义,常见错法是 post_number/visible_floor 都传(触发互斥
  校验)或把尾数当 visible_floor(删除楼层造成 post_number 与可见计数错位,
  深层链接假性越界),每次要烧 1-3 轮无效调用。
- 修复:read_shuiyuan_topic 新增 url 参数 —— 工具层解析 /t/<slug>/<id>
  [/<楼层>](兼容短链 /t/<id>、查询串、尾斜杠、非数字尾段如 /last;非本站
  域名与不可解析路径明确报错),链接尾数一律按 post_number 处理。传 url 时
  其余定位参数必须缺省;docstring 明确"链接尾数 = post_number"。topic_id
  改为可选(默认 0),无 url 时行为不变。
- 其他:ShuiyuanClient 暴露 site 属性供域名校验。测试 +7(_parseTopicUrl
  变体/拒绝外域与垃圾路径、url 聚焦楼层、无尾数读全帖、参数冲突拒绝)。
  全量 782 例 OK。

### 修复参考图平铺伪影:布尔开关 + fixed 钉值 + 文档纠正(2026-09-22)
- 现象:array/wolf 两个 chat 中带参考图的 generate_image 输出整幅被角色
  复制平铺(满屏小狼/麻雀),模型放弃参考图重画才正常。
- 根因(两因叠加):①ComfySwitchNode 的 switch 是 io.Boolean,而模板导出与
  mode_switch 绑定传的都是字符串 "False"/"True" —— 非空字符串恒真,分支
  永远走 on_true(EmptyLatentImage),参考 latent 从未被用作初始 latent
  (证据:带参考图输出是 1248x832 的 EmptyLatent 尺寸而非参考的 288x288);
  ②模型按 SD 直觉传 denoise=0.72/0.85(docstring 的 SD 式建议误导),从
  "全零 latent + 部分噪声"起采 → 特征平铺伪影;cfg=1.0 又令 negative
  prompt 失效,模型无法自救。
- 修复:①config 两份的 mode_switch 改真布尔 false/true(_parseModeSwitch
  本就接受);②sampler 绑定新增 fixed 钉值机制(优先级高于模型参数;拒绝
  钉 seed;validateBindings 校验 fixed 键存在),qwen 模板钉死
  denoise=1.0/cfg=1.0;③generate_image docstring 纠正 denoise 语义
  (编辑类模板经 conditioning 生效,须保持 1.0;cfg=1.0 使 negative 失效),
  并新增"宽高尽量取 256 的倍数(512/768/1024)"的生成友好提示。
- 测试:mini 模板开关改真布尔断言 is True/False;+3 例(fixed 覆盖模型
  参数、fixed 未知键报错、fixed 钉 seed 拒绝)。全量 785 例 OK;真实配置
  离线验证布尔分支与钉值生效。
