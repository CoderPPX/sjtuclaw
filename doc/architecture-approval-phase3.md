# Architecture - Approval Phase 3（体验与透明度）

> 对应 `doc/progress.md`「Approval 完善 Phase 3」。本文描述 Phase 3 的三块前端体验改进与一块后端风险提示，及其与 Phase 1/2 的整合。

## 1. 范围

| 改进 | 位置 | 解决 |
|------|------|------|
| 丰富审批卡片（diff/命令/风险） | 前端 + 后端 RiskHint | #6 原卡片只 dump JSON |
| 审批历史面板 | 前端 | #8 决策不可回看 |
| 超时倒计时 UX | 前端 | #9 过期后 banner 陈旧悬停 |

Phase 3 不改决策语义（模式/规则不变）；只增强**可读性**与**透明度**。沙箱仍属 Phase 4。

## 2. 风险提示：agent.approval.RiskHint（后端，可测）

`riskHint(tool_name, arguments) -> str`：返回**建议性**警告字符串或 `""`。放后端而非前端，使逻辑可单测且前后端一致（前端不再各写一套正则）。

- `run_command`：正则检测 `rm -r`/`rm`+glob（递归删除）、`sudo`、`curl|sh`/`wget|bash`（远程脚本）、`mkfs`、`dd of=`、`chmod`、重定向到绝对路径。
- `overwrite_file`：「overwrites an existing file」。
- 其余（`create_file`/`edit_file`/`copy_attachment_to_workspace`/`new_shell`/`select_skill`）：`""`。

**仅建议性**：不阻断、不自动决策、不写入 `resolved_by`。真正阻断仍靠 Phase 2 的 deny 规则。

## 3. 事件透传

`ApprovalRequiredEvent` 增 `risk_hint: str = ""`（默认空，向后兼容）。`_executeWithApproval`/`_gateSkillUse` 在 emit 时调 `riskHint(...)` 填入。Gateway SSE 序列化为 `approval_required.risk_hint`。前端收到后在卡片显示红色 `ad-risk` 行。

`ApprovalAutoApprovedEvent` 不带 risk_hint（已执行，无需再警示）。

## 4. 快照暴露超时

`permissionsSnapshot()` 增 `timeout_seconds`，前端 `loadPermissions` 据此设置 `permTimeout`，供倒计时。

## 5. 丰富审批卡片（前端 ApprovalDetails）

替换原 `<span class="ab-args">JSON.stringify</span>`，按 `tool_name` 渲染：

| tool | 渲染 |
|------|------|
| `run_command` | 命令代码块 + cwd + 风险提示（若有） |
| `create_file`/`overwrite_file` | 路径 + 内容 `<pre>`（`truncateLines` 15 行） |
| `edit_file` | 路径 + old(`-` 红)/new(`+` 绿) diff（各 6 行） |
| `copy_attachment_to_workspace` | attachment_id + target_path |
| `new_shell` | cwd 摘要 |
| `select_skill` | reason |
| 兜底 | `JSON.stringify` |

banner 改 `align-items:flex-start`、`max-width:640px` 容纳预览；`.ad` 限高 200px 可滚。

## 6. 审批历史面板（前端）

topbar「Approvals」按钮 -> 右侧 slide-over。打开时 `GET /approvals`（`listAll`），按 `created_at` 倒序，每行：tool（select_skill 显示 skill 名）、status（着色：approved/executed=petrol、rejected/expired=ember、pending=muted）、`fmtTime(created_at)`、`resolved_by`、`reason`。↻ 刷新。复用 Phase 2 的 `resolved_by` 字段，体现 auto vs user 决策来源。

## 7. 超时倒计时 UX（前端）

`pendingApproval` 出现时 `useEffect` 从 `permTimeout` 起 1s 步进倒数；banner 显示 `⏱ {n}s`；到 0：

- `setPendingApproval(null)` + 重置 reject 表单 + `showNotice("Approval timed out - claw was told it expired.")`。

消除 Phase 1/2 的陈旧态：服务端 `waitForDecision` 返回 expired 后，runtime 已把「expired」写入 ToolResult 发回前端；此前 banner 仍悬留，用户可能去点已失效的 approve/reject。现在倒计时到 0 同步清 banner。客户端倒数与服务端 `expireDue`（按 `created_at`）起点差一个 SSE 往返，可忽略。

## 8. 不变项

Phase 1（拒绝原因端到端、CLI 审批、skill 阻塞门）与 Phase 2（模式/规则/decide/auto 事件）的语义与接口全部保留。Phase 3 只新增 `risk_hint` 字段（默认空，向后兼容）与 `timeout_seconds` 快照键。
