# SJTUClaw Step 8 —— Workspace、Advanced Tool 与 Approval

> README.md 是唯一需求来源。Step0~Step7 已全部完成并通过验收。本任务仅完成：Workspace、Advanced Tool、Approval。**不要实现 Skill。**

---

# Goal

实现 Workspace Runtime。支持：Workspace、Update Tool、Shell Tool、Download Tool、Approval。所有能力必须接入已有 Tool Registry、Agent Runtime、Context Builder、Session、Gateway，不得绕过已有 Runtime。
AgentRuntime 提供两种执行模式：
异步可恢复模式：用于 Gateway。当遇到需要 Approval 的 Tool 时，保存当前 Loop 状态并立即返回一个“待审批”标记，后续由外部事件驱动继续执行。
同步交互模式：用于 CLI/Desktop。当遇到 Approval 时，阻塞当前线程，通过标准输入/图形界面获取用户决定后继续执行。
两种模式共享完全相同的 ToolExecutor、ApprovalManager 等组件，只是执行流控制方式不同。

---

# 全局约束

禁止实现：Skill、MCP、Remote Tool、多用户权限系统。

---

# 架构原则

所有会修改环境的 Tool 必须经过 AgentRuntime → ApprovalManager → ToolExecutor。不得 Tool → 修改文件，所有 Tool 必须通过 ToolExecutor。

---

# 新增目录

```
agent/workspace/
    workspace.py
    workspace_manager.py
    path_resolver.py

agent/approval/
    approval.py
    approval_manager.py
    approval_store.py
```

---

# Workspace

Workspace 是 Session 当前工作目录。至少包含：`workspace_id`、`root_path`、`created_at`。每个 Session 最多绑定一个 Workspace。

---

# Workspace Manager

负责：设置 Workspace、获取 Workspace、校验 Workspace、删除 Workspace。不得负责 Tool。

---

# Path Resolver

负责：解析相对路径、规范化路径、阻止 `..`、阻止绝对路径逃逸、阻止软链接逃逸。所有文件 Tool 必须经过 PathResolver。

---

# Workspace Tool

新增：`set_workspace`、`get_workspace`。Workspace 未设置时，所有涉及 Update Tool、Shell Tool、Download Tool、copy_attachment_to_workspace 必须返回错误，不得自动创建 Workspace。

---

# Attachment Tool

新增：`copy_attachment_to_workspace`。要求：只能读取当前 Session 的附件，目标路径必须位于 Workspace。成功后返回 success、source_attachment、target_path。

---

# Update Tool

至少支持：create_file、overwrite_file、edit_file。也允许统一实现 `update_file`，必须覆盖创建、覆盖、编辑。返回 success、tool_name、path、message。不得修改 Workspace 外文件。

---

# Shell Tool

新增：`new_shell`、`run_command`。
要求：new_shell 创建新 Shell，已存在 Shell 必须关闭，cwd 必须位于 Workspace。run_command 复用已有 Shell，保留环境变量、保留 cwd、保留 source 结果。执行前后必须验证 cwd 位于 Workspace，否则终止 Shell 并返回错误。返回 success、command、cwd、exit_code、stdout、stderr、timeout、truncated、message。

---

# Download Tool

新增：`create_download`。要求：只能注册 Workspace 内已有文件。返回 download_id、filename。不得返回文件内容，真正下载由 Gateway 完成。

---

# Approval

新增：ApprovalManager。Approval 是 Runtime 统一组件，不得由 Tool 自己等待用户。

---

# Approval Object

至少包含：`approval_id`、`session_id`、`tool_call_id`、`tool_name`、`arguments`、`status`、`created_at`。status：pending、approved、rejected、expired。

---

# Approval Manager

负责：创建 Approval、查询 Approval、批准、拒绝、超时。不得执行 Tool。

---

# Approval Store

负责 Approval 持久化。程序重启后 Pending Approval 必须恢复。

---

# Approval Flow

Update Tool、Shell Tool：LLM → Tool Call → ApprovalManager.create() → 返回 Pending → 等待用户 → 批准 → ToolExecutor → ToolResult → Agent Loop。拒绝：LLM → Tool Call → Approval → Reject → ApprovalResult → Agent Loop。Download Tool 直接执行，不经过 Approval。

---

# Pending Tool Call

在 Gateway 场景下，AgentRuntime 不得以同步阻塞的方式等待 Approval，必须保存 Pending Tool Call 并立即返回状态（例如返回 PendingApproval 响应），由 Gateway 后续通过 Approval API 重新触发继续执行。
在 CLI 场景下，AgentRuntime 可采用同步交互方式暂停等待用户输入（如 /approve 命令），不违反设计约束。

---

# Runtime Integration

Update Tool 需 Approval，Shell Tool 需 Approval，Download Tool 直接执行。所有 ToolResult、ApprovalResult、Error 必须进入 Session Messages。Summary 不得包含 Tool 内容。

---

# Gateway

新增 Approval API。至少：`GET /approvals`、`POST /approvals/{id}/approve`、`POST /approvals/{id}/reject`。Gateway 只负责展示、收集用户决定，不得执行 Tool。

---

# CLI

新增：`/workspace`、`/approval list`、`/approval approve`、`/approval reject`。CLI 调用 ApprovalManager。

---

# Atomic Task 1

实现 Workspace。Test：设置、获取、切换。

---

# Atomic Task 2

实现 PathResolver。Test：合法路径、非法路径、软链接逃逸，全部正确。

---

# Atomic Task 3

实现 Attachment Tool。Test：复制附件，Workspace 外失败，其它 Session 附件失败。

---

# Atomic Task 4

实现 Update Tool。Test：创建、覆盖、编辑，全部正常。

---

# Atomic Task 5

实现 Shell Tool。Test：new_shell、run_command、cwd 校验、Shell 复用，全部正常。

---

# Atomic Task 6

实现 Download Tool。Test：生成 download_id，Gateway 可查询。

---

# Atomic Task 7

实现 Approval。Test：创建、批准、拒绝、超时、恢复。

---

# Atomic Task 8

接入 AgentRuntime。Test：Update Tool、Shell Tool、Approval、Download，全部进入 Agent Loop。

---

# Atomic Task 9

接入 Gateway 与 CLI。Test：批准、拒绝、Pending 恢复，全部正常。

---

# Atomic Task 10

异常处理。Workspace 未设置、非法路径、Shell 越界、Approval 超时、Tool 崩溃，程序不得崩溃。

---

# 最终验收

## Workspace
✔ Session 绑定 Workspace
✔ PathResolver 生效
✔ Workspace 隔离

---

## Update Tool
✔ 创建
✔ 覆盖
✔ 编辑

---

## Shell Tool
✔ new_shell
✔ run_command
✔ Shell 复用
✔ cwd 校验

---

## Download Tool
✔ download_id
✔ Gateway 下载

---

## Approval
✔ Pending
✔ Approve
✔ Reject
✔ Timeout
✔ 持久化

---

## Runtime
✔ ToolResult 进入 Session
✔ ApprovalResult 进入 Session
✔ Summary 不包含 Tool
✔ Gateway 场景下请求不会因待审批而挂起，AgentRuntime 正确返回 pending 状态。
✔ CLI 场景下可同步等待用户审批。

---

## Gateway
✔ Approval API
✔ Download API

---

## README
确认 Step8 全部完成。不要实现 Step9。

---

# Forbidden

禁止新增：Skill、MCP、Remote Tool、权限系统。全部禁止。

---

完成全部验收后，仅输出：
```
Step8 completed successfully.
```