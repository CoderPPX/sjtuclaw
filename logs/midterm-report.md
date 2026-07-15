# SJTUClaw 中期报告

## 项目概述

### 开发环境
- Kubuntu 24.04 KDE Plasma 桌面
- Python 3.12 后端实现 agent 核心层、运行时和 Gateway 层
- 前端使用 React SPA（单页应用）构建网页 UI
- 使用 Textual 框架实现交互式命令行 TUI

### 架构概述

SJTUClaw 采用分层架构：

```
┌─────────────────────────────────────────────────────┐
│  入口层                                              │
│  ┌──────────┐  ┌──────────┐  ┌──────────────────┐   │
│  │ Textual  │  │  WebGUI  │  │   Scheduler      │   │
│  │   CLI    │  │ (React)  │  │ (APScheduler)    │   │
│  └────┬─────┘  └────┬─────┘  └────────┬─────────┘   │
│       │              │                 │            │
├───────┴──────────────┴─────────────────┴────────────┤
│  Gateway 层 (FastAPI)                                │
│  /chat, /sessions, /attachments, /approvals,         │
│  /commands, /tasks, /downloads                       │
├─────────────────────────────────────────────────────┤
│  Runtime 层                                    │
│  AgentRuntime (tool loop + approval + abort)         │
│  ContextBuilder | CompactionManager | ToolRegistry   │
│  ApprovalManager | SkillRegistry                     │
├─────────────────────────────────────────────────────┤
│  数据层                                              │
│  SessionStore | MemoryStore | ApprovalStore           │
│  SchedulerStore | AttachmentStore                     │
└─────────────────────────────────────────────────────┘
```

各层职责清晰：
- **入口层**：负责与用户交互，收集输入、展示输出。
- **Gateway 层**：服务层，路由外部请求到 Runtime，不包含任何业务逻辑。
- **Runtime 层**：核心 agent 逻辑，包括 LLM 调用、上下文构建、工具执行、审批管理、技能调用。
- **数据层**：持久化所有运行时数据（会话、记忆、审批、定时任务、附件）。

核心设计原则：**所有入口（CLI、Web、Scheduler）复用同一套 Runtime**，不能各自绕过底层逻辑单独调用 LLM 或直接修改状态。

---

## 已经实现的功能

### Step 0：基础 LLM 调用

1. 创建了完整的项目工程结构：`agent/`（核心层）、`gateway/`（网关层）、`app/`（入口层）、`config/`（配置）、`data/`（数据）、`skills/`（技能）
2. 实现了 `ModelConfig` 数据类，支持 type/base_url/api_key/model/max_tokens 的完整配置
3. 通过 `config/models.json` 管理 LLM 配置；`.gitignore` 排除 `config/*`，仅保留 `config/*.example.json` 作为模板，确保 API Key 不被提交到仓库
4. 使用 `config/models.example.json` 提供配置模板，用户复制为 `config/models.json` 并填写真实凭据
5. 接入了 Anthropic 和 OpenAI 两家 API：
   - `LLMClient` 统一封装，自动适配 provider 类型
   - `AnthropicAdapter` 和 `OpenAIAdapter` 分别处理两家 API 的消息格式转换
   - 构造 SDK client 时临时清除 `ANTHROPIC_*`/`OPENAI_*` 环境变量，防止 env 凭据泄漏覆盖 `models.json` 配置
6. 实现了以下错误检查并给出清晰提示：
   - API Key 为空 → `LLMError("models.json api_key is empty for model ...")`
   - Base URL 为空 → `LLMError("models.json base_url is empty for model ...")`
   - 不支持的 provider 类型 → `LLMError("Unsupported provider type: ...")`
   - 网络/API 调用失败 → `LLMError("LLM request failed: ...")`

### Step 1：多轮对话 Loop

1. 实现 `Conversation` 类管理消息历史，支持 `addMessage()`、`getMessages()`、`clear()` 等操作
2. Agent 循环（`AgentRuntime._runLoop`）在每次 LLM 调用时都携带完整 context（当前 session 的 messages），实现多轮记忆
3. 对话逻辑从终端 IO 中完全拆分：
   - `AgentRuntime.run()` 用于非流式调用
   - `AgentRuntime.runStream()` 用于流式调用，通过 `on_event` 回调实时推送 `AssistantDeltaEvent`、`ToolCallEvent` 等事件
4. 实现了 `/exit` 命令，由 `CommandRegistry` 处理为 `ExitIntent`，CLI 收到后调用 `self.exit()` 退出

### Step 2：多 Session 管理与持久化

1. 设计了 `Session` 类，包含以下字段：
   - `session_id`（UUID 唯一标识）
   - `title`（用户可自定义名称）
   - `workspace_path`（不可变工作区路径，创建时绑定）
   - `conversation`（独立的消息历史）
   - `created_at`、`updated_at`（时间戳）
   - `summary`（压缩摘要）
   - `compacted_up_to`（压缩进度）
2. 通过 `SessionStore` 将每个 session 持久化为独立 JSON 文件，路径为 `data/sessions/<sessionId>.json`
3. 实现了 `SessionManager`：支持 `new()`、`list()`、`switch()`、`rename()`、`delete()` 和 `loadOrGet()`
4. 程序重启后自动从磁盘恢复所有历史 session
5. 实现了 `/session new`、`/session list`、`/session switch <name>`、`/session rename <name>`、`/session delete` 等命令
6. 引入了 `ContextBuilder` 雏形，负责从稳定上下文（system prompt、soul）和当前 session messages 组装 LLM 输入

### Step 3：System Prompt、Soul 与 Memory

1. **System Prompt**：从 `config/system_prompt.md` 独立加载，定义 claw 的基本行为规则和工具使用指南；不属于 session messages，不会被对话覆盖
2. **Soul**：从 `config/soul.md` 独立加载，定义 agent 的风格和人格设定
3. **Memory**：
   - `MemoryStore` 文件存储，每个 memory 存为 `data/memory/<memoryId>.json`
   - 支持 `/memory add <content>`、`/memory list`、`/memory delete <memoryId>` 命令
   - Memory 跨 session 可见，属于长期稳定上下文
4. 消息组装顺序（`ContextBuilder.build()`）：
   ```
   System Prompt → Soul → Skill Index → Memory → Selected Skill → Summary → Recent Session Messages
   ```
5. 明确了稳定上下文边界：system prompt、soul、memory 不会被普通对话历史覆盖或修改

### Step 4：上下文压缩（Compaction）

1. 为 Session 增加了 `summary`（`Summary` 对象）和 `compacted_up_to`（整数索引）属性
2. 实现了 `CompactionManager`：
   - `compactIfNeeded()`：自动触发，基于 `TokenEstimator` 估算总 token 数，超过 `context_compaction_threshold` 时压缩
   - `compactNow()`：手动 `/compact` 命令，强制压缩
3. 压缩流程：
   - 选择未压缩的旧 turns（超出 `keep_recent_turns` 的部分）
   - 调用 `Summarizer`（使用 LLM）将旧消息 + 已有 summary 合并为新的 summary
   - 推进 `compacted_up_to` 索引
   - 压缩后在会话中展示压缩结果（旧消息数量、保留消息数量、summary 预览）
4. 失败保护（§4.7）：
   - Summarizer 调用失败时：不推进 `compacted_up_to`，不删除旧消息
   - 通过 `max_iterations=10` 限制单次压缩的最大迭代次数
5. Compaction 只处理 conversation context，不处理 system prompt、soul 和 memory
6. 压缩后的上下文结构：
   ```
   System Prompt → Soul → Memory → Summary → Recent Messages
   ```

### Step 5：Tool 调用

1. 定义了统一 Tool 体系：
   - `Tool`（抽象基类）：提供 `definition` 和 `execute()` 接口
   - `ToolDefinition`：name、description、parameters（JSON Schema）、safety_level（read_only/write/shell）
   - `ToolRegistry`：注册、查找、列出所有 tool
   - `ToolExecutor`：验证参数后执行 tool，支持参数类型校验
2. 实现了 4 个只读 tool（超过要求的 3 个）：
   - `current_time`：获取当前时间
   - `list_dir`：列出目录内容（相对路径解析到 workspace）
   - `read_file`：读取文本文件（支持 max_bytes 截断）
   - `search_file`：搜索文件内容（支持正则和 glob 过滤）
3. 实现了 provider-agnostic 的 tool calling 协议：
   - `AnthropicAdapter`：原生 tool_use block
   - `OpenAIAdapter`：function calling 格式
   - 统一转换为内部 `ToolCall` / `ToolResult` 对象
4. Agent loop 升级为 tool-calling loop：
   ```
   用户输入 → buildContext → callLLM
     → 如果返回 final，结束
     → 如果返回 tool_call(s)，执行工具
     → 将 tool_result 加入 session messages
     → 再次 buildContext → callLLM
     → 直到得到 final
   ```
5. 无总迭代次数上限；单轮 tool 批量上限通过 `max_tool_calls_per_turn`（默认 5）控制

### Step 6：Gateway 与图形化操作入口

1. **Gateway Server**（FastAPI）：
   - 独立启动命令 `python -m app.webserver`，长期运行
   - 通信协议：HTTP REST + SSE（Server-Sent Events）流式输出
   - 路由体系：
     - `/chat`（非流式）/ `/chat/stream`（流式）/ `/chat/abort`
     - `/sessions`（CRUD）
     - `/attachments`（上传/列表/下载/删除）
     - `/approvals` 和 `/permissions`（审批管理）
     - `/commands/search`、`/commands/complete`、`/commands/dispatch`
     - `/tasks`（定时任务管理）
     - `/downloads`（文件下载）
     - `/config`（配置管理）
     - `/workspace`（工作区验证）
     - `/health`（健康检查）
   - 单次请求失败不影响 Gateway 进程

2. **WebGUI 图形化入口**（React SPA，单页应用）：
   - 支持消息输入、流式展示 assistant 回复
   - 展示当前 session 的历史消息（支持切换 session）
   - 展示 session 列表、创建新 session、切换 session
   - 展示 Gateway 返回的错误信息
   - 附件上传（支持拖拽、粘贴、文件选择三种方式）
   - 审批弹窗（批准/拒绝带理由）
   - 定时任务管理面板（创建一次性/周期性任务、查看状态和执行历史）
   - 配置管理页面（切换模型、修改运行时配置）
   - API Key 不进入前端，所有消息经过 Gateway

3. **附件系统**（§6.5）：
   - `AttachmentStore` + `AttachmentIndex` 实现
   - 附件存储于 `data/sessions/<sessionId>/attachments/`
   - 附件 metadata 按 session 隔离，一个 session 不能看到另一个 session 的附件
   - 支持附件内容通过 `read_attachment` tool 读取，或通过 `copy_attachment_to_workspace` 拷贝到 workspace

4. **Runtime 复用**（§6.3）：
   - CLI、WebGUI、Scheduler 都通过 `AgentRuntime.run()` / `runStream()` 调用
   - Gateway 不绕过 context builder、session store、tool registry 和 compaction

### Step 7：Scheduler 定时任务

1. **CronScheduler**（基于 APScheduler BackgroundScheduler）：
   - 支持一次性任务（`DateTrigger`）和周期性任务（`CronTrigger`）
   - 支持系统启动后恢复未完成任务
   - 周期性任务：上一次执行失败不影响下一次触发
   - 任务执行时间长于间隔时，APScheduler 自动跳过重叠执行
   - 任务取消后不再产生未来触发

2. **SchedulerTask** 数据结构：
   - `task_id`、`session_id`、`name`、`prompt`（任务内容）
   - `cron_expression` / `run_at`（触发计划）
   - `enabled`、`status`（waiting/running/completed/failed/disabled）
   - `created_at`、`updated_at`
   - `is_one_shot` 属性区分一次性/周期性

3. **SchedulerManager**：
   - `start()`/`stop()` 控制调度器生命周期
   - `createTask()`、`updateTask()`、`deleteTask()`、`enableTask()`、`disableTask()`、`triggerTask()`
   - `listTasks()`、`getTask()`、`nextRunTime()`、`listRuns()`
   - `_handleTrigger()`：任务到期后调用 `AgentRuntime.run()`，记录执行历史

4. **任务持久化**：`SchedulerStore` 和 `SchedulerRunStore`，分别保存任务定义和执行历史

5. **WebGUI 任务面板**：创建一次性/周期性任务、查看任务列表、状态、执行结果、重复规则和下一次触发时间

### Step 8：Workspace、Advanced Tool 与 Approval

1. **Workspace 系统**（§8.1）：
   - `WorkspaceManager`：每个 session 绑定一个不可变的工作区目录
   - `Workspace`：封装 root_path，提供路径验证
   - `PathResolver`：解析相对路径，拒绝 `../` 和绝对路径绕过
   - Tool 参数中的相对路径按 workspace 解析，`../` 的尝试会被拒绝
   - 未设置 workspace 时，涉及文件操作的 tool 返回明确错误

2. **Update Tools**（§8.2）：
   - `create_file`：创建新文件（已存在时报错）
   - `overwrite_file`：覆盖文件内容（不存在则创建）
   - `edit_file`：查找替换方式编辑文件（支持 unique 检查 和 replace_all）
   - 所有 update tool 的 safety_level 设为 `write`，需经 approval

3. **Shell Tools**（§8.3）：
   - `new_shell`：启动新 shell（关闭已有 shell），cwd 在 workspace
   - `run_command`：在已有 shell 中执行命令，支持 cwd 和环境变量持久化
   - 命令执行结果包含：exit_code、cwd、stdout、stderr、超时标记、截断标记
   - 执行前后检查 cwd 是否仍在 workspace 内，shell 逃逸时自动终止

4. **Download Tool**（§8.4）：
   - `create_download`：将 workspace 内文件注册为可通过 Gateway 下载的临时入口
   - `DownloadRegistry` 管理下载 ID 到文件路径的映射
   - `DownloadRouter` 提供 HTTP 下载端点

5. **Approval 系统**（§8.5）：
   - `ApprovalManager` 管理 tool 执行前的审批生命周期
   - 四种权限模式（§6.2）：
     - `ask`：每次 write/shell 操作都需用户审批
     - `accept_edits`：自动批准 write 操作，shell 需审批
     - `plan`：拒绝所有 write/shell 操作
     - `full`：自动批准所有操作
   - 支持 allow/deny 规则（glob 匹配），可设置 persistent（持久）或 session（临时）作用域
   - 审批超时机制（默认 300 秒），超时后自动标记为 expired
   - 拒绝时可输入理由，反馈给模型
   - 支持 approval history 查看

6. **Agent Loop 接入**（§8.6）：
   - `_executeWithApproval()` 在工具执行前检查 safety_level，需要审批的 tool 先调用 `ApprovalManager.decide()`
   - 自动决策管道：deny rules → plan → auto → allow rules → accept_edits(write) → 弹出审批
   - CLI 模式：inline input() 收集用户决定
   - 网关模式：保存为 pending，通过 `/approvals` API 异步决策
   - Tool result、approval 拒绝结果和错误都写入 session messages

### Step 9：Skill System

1. **Skill 结构**：
   - 每个 skill 为 `skills/<name>/SKILL.md` 目录，可附带 assets/、references/ 等资源
   - SKILL.md 包含 name、description、instructions 等字段
   - 已实现 3 个 skill：`course-report`（课程报告生成）、`material-summary`（资料汇总）、`presentation-outline`（展示大纲）

2. **Skill Registry**：
   - 启动时扫描 `skills/` 目录，识别所有有效 skill
   - 只加载 name/description 建立轻量索引；完整内容在需要时按需加载
   - `index()` 返回 `[{name, description}]` 用于 context builder 注入
   - 解析失败的 skill 不会被注册

3. **Skill 调用方式**：
   - 用户显式调用：`/skill <skill-name> <task>`
   - 模型自主选择：context builder 在上下文中注入 skill 索引，模型通过 `select_skill` tool 选择
   - 自主选择需经过 approval 门控（`_gateSkillUse`）
   - Skill 使用记录持久化到 `data/skill_usage/`，包含 skill 名称、session、来源（explicit/auto）、用户任务、时间

4. **Agent Loop 接入**：
   - 显式调用：在 `run()/runStream()` 的 `skill_name` 参数中传入，`_prepare()` 阶段加载 skill 内容
   - 自主选择：通过 `select_skill` tool，经 approval 后加载
   - Skill 内容（名称、描述、指令、模板等）通过 `ContextBuilder` 加入上下文
   - Skill 不替代现有能力：文件写入仍然经过 workspace update tool + approval

### 其他已实现的重要功能

1. **Cooperative Abort**（协作式中止）：
   - 每个 session 独立的 `threading.Event`，通过 `abort()` 设置
   - Agent loop 在 5 个安全检查点检查中止信号
   - 中止后剩余 tool call 被标记为 aborted，session 持久化后退出

2. **Per-session Lock**：
   - 每个 session 独立的 `threading.Lock`，防止并发对同一 session 造成数据竞争

3. **Slash Command 框架**：
   - `CommandRegistry`：注册、派发、补全命令
   - `IntentExecutor`：服务端执行 create_session、switch_session、rename_session、delete_session、set_permission_mode 等 intent
   - 支持子命令补全（如 `/memory`, `/skill` 系列命令）
   - 支持 hidden 标记，WebGUI 中隐藏有 UI 替代的 command

4. **Textual TUI**（替代原有 stdin/stdout CLI）：
   - 布局为 Header + Conversation + BottomArea（CommandPalette + Status | Input）
   - 支持所有 slash command 输入和补全
   - 流式展示 assistant 回复
   - 审批弹窗模式
   - `/session switch <name>` 按标题切换，`/session rename <name>` 重命名当前 session

5. **配置文件系统**：
   - `config/models.json`：LLM 模型配置
   - `config/system_prompt.md`：系统提示词
   - `config/soul.md`：Agent 人格配置
   - `config/runtime.json`：运行时参数（压缩阈值、保留轮数、最大 tool 迭代次数）
   - `config/permissions.json`：审批模式、allow/deny 规则
   - 所有配置加载失败均抛出明确异常

## 待实现的功能

1. **更完善的 UI 打磨**：WebGUI 支持多模态输入（图片、音频）、更好的移动端适配
2. **Sandbox / 容器化 workspace**：在沙箱或容器中执行 shell 命令，增强安全性
3. **更多外部平台接入**：接入飞书、微信、Discord 等社交软件作为额外入口
4. **插件系统**：允许第三方通过插件扩展 tool、skill 和 command
5. **多模型对话**：同一会话中切换不同模型进行对比
6. **Prompt 管理**：可视化编辑 system prompt、soul、skill 内容

---

## 实现统计

| Step | 内容 | 状态 |
|------|------|------|
| Step 0 | 基础 LLM 调用 | ✅ 完成 |
| Step 1 | 多轮对话 Loop | ✅ 完成 |
| Step 2 | 多 Session 与持久化 | ✅ 完成 |
| Step 3 | System Prompt、Soul 与 Memory | ✅ 完成 |
| Step 4 | 上下文压缩 Compaction | ✅ 完成 |
| Step 5 | Tool 调用 | ✅ 完成 |
| Step 6 | Gateway 与图形化入口 | ✅ 完成 |
| Step 7 | Scheduler 定时任务 | ✅ 完成 |
| Step 8 | Workspace、Advanced Tool 与 Approval | ✅ 完成 |
| Step 9 | Skill System | ✅ 完成 |

共实现 10 个 Step，所有 Step 0-9 的功能已全部完成。
