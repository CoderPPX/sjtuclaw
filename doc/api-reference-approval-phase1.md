# API Reference - Approval Phase 1

> 对应 `doc/progress.md`「Approval 完善 Phase 1」。仅列 Phase 1 新增/变更的公开接口；既有未变接口见 `doc/api-reference-step8.md`。

## agent.approval.ApprovalManager

```python
class ApprovalManager:
    def __init__(self, timeout_seconds: int = 300) -> None
    interactive: bool            # getter/setter；True=CLI 同步审批，False=Web 异步
    timeout_seconds: int         # getter

    def requiresApproval(self, safety_level: str) -> bool
    def expireDue(self) -> int
    def createApproval(
        self, session_id: str, tool_call_id: str, tool_name: str,
        arguments: dict[str, Any],
    ) -> ApprovalRequest
    def approve(self, approval_id: str) -> ApprovalRequest | None
    def reject(self, approval_id: str, reason: str = "") -> ApprovalRequest | None
    def waitForDecision(self, approval_id: str, poll_interval: float = 0.3) -> ApprovalRequest | None
    def markExecuted(self, approval_id: str) -> None
    def get(self, approval_id: str) -> ApprovalRequest | None
    def listPending(self) -> list[ApprovalRequest]
    def listAll(self) -> list[ApprovalRequest]
    def deleteForSession(self, session_id: str) -> None
```

**Phase 1 变更：**
- `createApproval` interactive 分支：改为调用 `_approvalPrompt` 生成可读摘要；reject 时再 `input("Reason (optional, shown to claw): ")` 收集原因，空则回退 `"rejected by user"`。签名不变。
- **新增** `_approvalPrompt(self, tool_name: str, arguments: dict[str, Any]) -> str`：按工具渲染 CLI 提示文案（`run_command` 显示命令、`select_skill` 显示 skill 名+reason、`create_file`/`overwrite_file`/`edit_file` 显示路径、`copy_attachment_to_workspace` 显示 target_path、`new_shell` 显示 cwd，其余 fallback 到 `Approve {tool_name}?`）。属内部辅助（下划线前缀），列此供参考。

## agent.runtime.AgentRuntime

```python
class AgentRuntime:
    def run(self, session_id: str, user_message: str, skill_name: str | None = None) -> str
    def runStream(
        self, session_id: str, user_message: str,
        on_event: Callable[[RuntimeEvent], None],
        skill_name: str | None = None,
    ) -> str
    def setSkillRegistry(self, registry) -> None
    def usageTracker(self) -> SkillUsageTracker
    def setLlmClient(self, llm_client: LLMClient) -> None
```

**Phase 1 变更（内部方法，agent loop 调用）：**
- **变更** `_executeWithApproval(self, session_id, tc, conversation, on_event) -> ToolResult`：reject/expired/missing 分支的 `ToolResult.result` 追加 `approval.reason`（格式 `Approval {status} for {tool}: {reason}`，无 reason 则不带后缀）。签名不变。
- **新增** `_gateSkillUse(self, session, tc, conversation, on_event) -> None`：自主 `select_skill` 的阻塞审批门。创建 approval -> 按 interactive/Web/unattended 三分支决策 -> 批准则 `markExecuted`+`_handleSelectSkill`；否则 `_skillDenied`。
- **新增** `_skillDenied(self, tc, conversation, reason: str) -> None`：追加 `ToolResultMessage(tool_name="select_skill", is_error=True)`，content = `Skill use not approved ({reason}).`。
- agent loop 中 `select_skill` 分支由直接调 `_handleSelectSkill` 改为调 `_gateSkillUse`。

## agent.runtime.StreamEvents

`ApprovalRequiredEvent` 未变（`approval_id/tool_name/arguments`）。`select_skill` 审批复用此事件，`tool_name="select_skill"`、`arguments={skill_name, reason}`。

## app.runtime（buildRuntime）

```python
def buildRuntime(interactive: bool = False) -> None
```

**Phase 1 变更：** 新增 `interactive` 参数（默认 `False`，Web/Gateway 行为不变）。`interactive=True` 时 `ApprovalManager.interactive = True`，供 CLI 入口使用。

## app.cli（新包）

```python
# app/cli/main.py
def main() -> int
```

CLI 入口。argparse：`--workspace/-w`（缺失则启动时 `input("Workspace path: ")`）、`--name`（会话标题）。

行为：
- `buildRuntime(interactive=True)`；创建绑定 workspace 的 session。
- REPL：`/workspace <path>`（开新 session 切工作区）、`/new`、`/exit`（或 EOF/Ctrl-C）；其余行 `runtime.run(session_id, line)`，审批在 run() 内经 `input()` 同步进行。
- 返回 0（正常退出）/ 1（无 workspace 或 session 创建失败）。

运行：`python -m app.cli` 或 `python -m app.cli.main`。

## gateway.ApprovalRouter

```python
def createApprovalRouter(approval_manager: ApprovalManager) -> APIRouter
# 路由（未变）：
#   GET    /approvals
#   GET    /approvals/{approval_id}
#   POST   /approvals/{approval_id}/approve
#   POST   /approvals/{approval_id}/reject   body: RejectPayload{reason: str = ""}
```

**Phase 1：** 路由签名不变。`reject` 的 `reason` 现在承载用户真实输入（WebGUI 不再硬编码），并由 runtime 写入 `ToolResult`。

## app.webgui.index.html（前端，无 Python API）

Phase 1 变更点：
- `resolveApproval(decision, reason)`：reject body 写入真实 reason（空则 `"rejected by user"`）。
- approval banner：Reject 改两步（内联 `ab-reason` 输入 + Confirm/Cancel）；对 `select_skill` 显示 `Skill '<name>'` + reason 而非裸工具名。
- 新增状态 `rejecting`/`rejectDraft`，样式 `.ab-reject-form`/`.ab-reason`/`.ab-confirm-reject`/`.ab-cancel`。
