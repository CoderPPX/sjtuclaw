# API Reference - Approval Phase 3

> 对应 `doc/progress.md`「Approval 完善 Phase 3」。列 Phase 3 新增/变更接口；Phase 1/2 接口见 `doc/api-reference-approval-phase1.md` / `api-reference-approval-phase2.md`。

## agent.approval.RiskHint（新模块）

```python
def riskHint(tool_name: str, arguments: dict[str, Any]) -> str
```

返回**建议性**风险警告字符串（非空）或 `""`。仅用于 UI 提示，不阻断、不决策、不写入审批记录。

检测项（`run_command`）：递归删除（`rm -r`/`rm`+glob）、`sudo`、`curl|sh`/`wget|bash`、`mkfs`、`dd of=`、`chmod`、重定向到绝对路径。`overwrite_file` -> `"overwrites an existing file"`。其余工具 -> `""`。

## agent.approval.ApprovalManager

```python
def permissionsSnapshot(self) -> dict[str, Any]
```

Phase 3：返回增 `timeout_seconds` 键：
```
{ "mode", "valid_modes", "timeout_seconds", "allow", "deny" }
```

## agent.runtime.StreamEvents

```python
@dataclass
class ApprovalRequiredEvent:
    approval_id: str
    tool_name: str
    arguments: dict[str, Any]
    risk_hint: str = ""   # 新增（Phase 3），默认空，向后兼容
```

`ApprovalAutoApprovedEvent` 不变。

## agent.runtime.AgentRuntime

`_executeWithApproval` / `_gateSkillUse` 在 emit `ApprovalRequiredEvent` 时调 `riskHint(tool_name, arguments)` 填 `risk_hint`。签名不变。

## gateway.GatewayServer

`_serializeEvent` 的 `approval_required` 分支增 `"risk_hint": ev.risk_hint`。

## gateway.ApprovalRouter

不变。`GET /approvals` 返回的每个审批 dict 含 `resolved_by`（Phase 2），历史面板据此显示决策来源。

## app.webgui/index.html（前端，无 Python API）

Phase 3 变更点：
- `ApprovalDetails` 组件（按工具渲染 diff/命令/路径/风险，替换 JSON dump）。
- `truncateLines(text, maxLines)`、`fmtTime(iso)` 辅助。
- topbar「Approvals」按钮 + 历史 slide-over（`GET /approvals`，倒序，status 着色）。
- `approval_required` SSE 事件捕获 `risk_hint`；banner 倒计时 `⏱ {n}s`（`useEffect` 从 `permTimeout` 倒数，到 0 清 banner + notice）。
- `loadPermissions` 同时取 `timeout_seconds` -> `permTimeout`。
- 新增状态 `permTimeout`/`approvalCountdown`/`showHistory`/`history`；辅助 `openHistory`。
- 样式：`.ab-head`/`.ab-countdown`/`.ad*`/`.hist-*`/`.hist-btn`。
