# Chat 实施方案

## 目标

在 `Session` 之外新增一个平级的 `Chat` 会话域，用于不绑定工作区的纯对话。`Chat` 可以：

- 与模型持续对话并保存历史；
- 上传、预览并读取所属附件；
- 调用 Shuiyuan 工具（包括仍受审批机制保护的写操作）。

`Chat` 不可以：

- 绑定或访问 workspace；
- 调用文件读取、创建、覆盖、编辑、搜索或下载工具；
- 创建 shell 或执行命令；
- 调用 skill 选择、资源读取或脚本执行工具；
- 创建依赖 Session/workspace 的定时任务。

现有 `Session` 的语义、API、默认工具集合和工作区行为必须保持不变。

## 一、领域模型与持久化

1. 新增 `agent/chats/Chat.py`。
   - `Chat` 与 `Session` 平级，不继承 `Session`。
   - 使用独立的 `chat_id`、标题、`Conversation`、创建/更新时间、摘要、压缩游标和已呈现附件集合。
   - 不定义 `workspace_path`，从模型层消除工作区绑定能力。
   - 不定义 `selected_skill`，因为 Chat 不开放 skill 工具。
   - 为共享的 ContextBuilder/附件服务提供只读的内部兼容标识，但公开 API 始终使用 `chat_id`。

2. 新增 `agent/chats/ChatStore.py`。
   - 保存到 `data/chats/<chat_id>.json`，与 `data/sessions/` 完全隔离。
   - JSON 中不出现 workspace 字段。
   - 原子写入并恢复消息、时间戳、摘要、压缩状态与附件呈现状态。

3. 新增 `agent/chats/ChatManager.py`。
   - 提供 `new/list/loadOrGet/rename/delete/save/saveAll/current`。
   - 创建 Chat 只需要标题，不接受 workspace 参数。
   - 删除时级联清理附件与审批记录。

## 二、运行时权限边界

1. `AgentRuntime` 同时注入 `SessionManager` 与 `ChatManager`。
2. 保留现有 `run/runStream` 作为 Session 入口，新增 `runChat/runChatStream`。
3. Session 路径继续：
   - 加载 Session；
   - 重新绑定持久化的 workspace；
   - 支持显式/自动 skill；
   - 暴露完整工具集。
4. Chat 路径：
   - 只加载 Chat，不调用 `WorkspaceManager`；
   - 不加载 skill；
   - 只向模型暴露 `read_attachment` 和所有已注册的 Shuiyuan 工具。
5. 工具隔离实施两层防线：
   - 模型输入层：过滤传给 LLM 的 tool definitions；
   - 执行层：即使模型或调用方伪造未授权 tool call，也返回权限错误且不进入审批/执行器。
6. Chat 继续复用上下文构建、摘要压缩、附件呈现、图片多模态绑定与生成图片持久化能力。

## 三、Gateway API

1. 新增 `/chats` 路由：
   - `GET /chats`
   - `POST /chats`
   - `GET /chats/{chat_id}`
   - `PATCH /chats/{chat_id}`
   - `DELETE /chats/{chat_id}`
2. 扩展聊天请求，使用明确的 `context_type: "session" | "chat"`：
   - Session 继续使用 `session_id`，保持旧客户端兼容；
   - Chat 使用 `chat_id`；
   - `/chat`、`/chat/stream`、`/chat/abort` 根据类型路由到对应运行时入口。
3. 附件 API 支持 `chat_id`，并要求 `session_id` 与 `chat_id` 恰好提供一个。
   - 物理存储继续按所有者 ID 隔离；
   - Chat 上传、列表、预览和删除不需要 workspace。
4. Chat API 不挂载 workspace、scheduler 或 session slash-command 语义。

## 四、Pet 迁移

1. `PetApp` 改为注入 `ChatManager`，不再依赖 `SessionManager`。
2. Pet 持久化 `data/pet_chat.json` 中的 `chat_id`，不再创建 `data/pet_workspace`。
3. Pet 后台线程调用 `runChatStream`。
4. “新对话”和信息提示改为 Chat 术语。
5. Pet 因使用 Chat 自动继承相同的附件/Shuiyuan 工具白名单，并失去 workspace、文件与 shell 能力。

## 五、Web UI 设计与交互

采用 high-end visual design 的 Soft Structuralism × Editorial Split 方向，延续当前 IBM Plex 字体和主题变量，不引入通用模板化界面。

1. 在侧栏加入具备双层 bezel 的 `Chat / Session` 模式切换器：
   - Chat 是轻量、无工作区的对话空间；
   - Session 是绑定 workspace 的工作空间。
2. 两种模式分别加载、创建、切换、重命名和删除各自的数据。
3. Chat 创建使用轻量命名对话框，不出现 workspace 选择器；Session 创建流程保持原状。
4. 顶栏增加清晰的模式徽标：
   - Chat 显示 “Conversation · Shuiyuan + attachments”；
   - Session 显示不可变 workspace 路径。
5. Chat 模式隐藏或禁用：
   - Skills 首页与 `/skill` 入口；
   - Tasks；
   - workspace 相关提示和命令入口。
6. Chat 模式保留：
   - 文件上传、拖放、粘贴与附件预览；
   - Shuiyuan 写操作的审批 UI；
   - 生成图片附件。
7. 使用自定义 cubic-bezier、轻微位移/透明度过渡和双层结构边缘；移动端模式切换器折叠为紧凑双按钮，避免新增横向溢出。

## 六、验证与回归

1. 单元测试：
   - Chat 模型、Store、Manager 的创建/加载/重命名/删除；
   - Chat JSON 不含 workspace；
   - Chat 工具定义只含附件与 Shuiyuan；
   - 伪造 `read_file`、`create_file`、`edit_file`、`run_command`、skill 调用均被执行层拒绝；
   - Chat 不触发 workspace bind；
   - Session 的完整工具和 workspace 绑定行为不变。
2. Gateway 测试：
   - `/chats` CRUD；
   - Chat 流式路由选择；
   - Chat 附件上传与隔离；
   - 旧 Session 请求仍兼容。
3. Pet 测试：
   - 创建/恢复 Chat；
   - 调用 `runChatStream`；
   - 不创建 pet workspace。
4. 前端：
   - 执行 `npm run build:webgui`；
   - 检查构建产物与响应式 CSS。
5. 全量回归：
   - 执行 Python 测试套件；
   - 更新 Graphify 索引，确认新增 Chat 调用链已进入项目知识图谱。

## 完成标准

- Chat 在模型、持久化、API 和 UI 上均为 Session 的平级概念；
- Chat 无 workspace 字段且无法执行 workspace/file/shell/skill 工具；
- Chat 的附件和 Shuiyuan 工具可用，写操作仍遵循现有审批策略；
- Pet 只使用 Chat；
- Session 与现有客户端行为保持兼容；
- 测试与 Web UI 构建通过。
