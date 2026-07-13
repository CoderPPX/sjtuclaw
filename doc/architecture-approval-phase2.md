# Architecture - Approval Phase 2（审批模式 + allow/deny 规则）

> 对应 `doc/progress.md`「Approval 完善 Phase 2」。本文描述 Phase 2 引入的权限模式与规则子系统，及其与 Phase 1 决策流的整合。

## 1. 范围

Phase 2 引入两个相互正交的安全策略维度：

| 维度 | 取值 | 来源 |
|------|------|------|
| 模式 (mode) | `ask` / `accept_edits` / `plan` / `auto` | `config/permissions.json`（启动默认）+ UI 运行时切换 |
| 规则 (rules) | allow / deny，glob 匹配工具签名 | `config/permissions.json`（persistent）+ API/UI 添加（session/persistent） |

未引入：沙箱（Phase 4）、diff 预览/历史面板（Phase 3）。

## 2. 配置：config/permissions.json（可选）

```
{ "mode": "ask", "allow": [...], "deny": [...], "timeout_seconds": 300 }
```

- 缺失 -> 默认（mode=ask、空规则、timeout 300），**不报错**（增强配置，非 Step 强制）。
- 存在但非法 -> `PermissionsConfigError`（CLAUDE.md：存在的配置不静默回退）。
- 由 `loadPermissionsConfig()` 在 `buildRuntime()` 一次性加载，注入 `ApprovalManager`。
- persistent 规则的新增（`POST /approvals/rules` scope=persistent / UI「Always allow」）经 `savePermissionsConfig()` 原子写回。

规则结构 `{tool, pattern, scope}`：`pattern` 是 glob；`scope` = `persistent`（写盘）/ `session`（内存）。

## 3. 决策管线：ApprovalManager.decide()

`decide(session_id, tool_call_id, tool_name, arguments, safety) -> ApprovalRequest`，是 Phase 2 的统一入口（`_executeWithApproval` / `_gateSkillUse` 调用它）。顺序（安全优先）：

```
1. deny 规则命中        -> rejected, resolved_by="deny",   reason="denied by rule: ..."
2. mode == plan         -> rejected, resolved_by="plan",   reason="plan mode: execution disabled"
3. mode == auto         -> approved, resolved_by="auto:mode", reason="auto-approved (mode: auto)"
4. allow 规则命中       -> approved, resolved_by="auto:rule",  reason="auto-approved (rule: ...)"
5. mode == accept_edits 且 safety==write -> approved, resolved_by="auto:mode"
6. 其余（ask / accept_edits+shell / 未命中）-> createApproval:
     - CLI(interactive): input() 同步决策, resolved_by="user"
     - Web: pending, 等 /approvals API, 决策后 resolved_by="user"
```

deny 优先于一切（含 auto 模式），是安全兜底。`accept_edits` 只对 `safety==write` 放行，shell 仍询问。`select_skill` 传 `safety=shell`，故 `accept_edits` 不自动批准 skill 使用。

返回的 `ApprovalRequest` 可能已是终态（approved/rejected，自动）或 pending（待用户）。`resolved_by` 字段记录决策来源，供透明展示与审计。

## 4. 签名匹配

`_signature(tool_name, arguments)` 给出规则 pattern 的匹配对象：

| tool | signature |
|------|-----------|
| `run_command` | `arguments["command"]` |
| `create_file` / `overwrite_file` / `edit_file` | `arguments["path"]` |
| `copy_attachment_to_workspace` | `arguments["target_path"]` |
| `new_shell` | `arguments["cwd"]` |
| `select_skill` | `arguments["skill_name"]` |

`matchRule` 用 `fnmatch.fnmatchcase`（大小写敏感）匹配 `signature` 与 `rule.pattern`，且 `rule.tool` 必须相等（规则按工具隔离）。

## 5. 与 agent loop 的整合

`_executeWithApproval`（write/shell）与 `_gateSkillUse`（自主 skill）改为：

1. 查 safety（read_only 直接执行）。
2. `am.decide(...)`。
3. 自动批准（`resolved_by` 以 `auto` 开头）-> 执行 + 发 `ApprovalAutoApprovedEvent`（透明，不静默）+ `markExecuted`。
4. 自动拒绝（`resolved_by` in `plan/deny`）-> 不执行，返回含 reason 的 `ToolResult`。
5. pending -> Phase 1 的 CLI/Web/unattended 流程（Web 发 `ApprovalRequiredEvent` + `waitForDecision`；unattended fail-fast）。

**对 scheduler 的收益**：unattended 路径的 fail-fast 现在只作用于 needs-prompt 的 pending 请求；若有 allow 规则或 auto 模式，`decide()` 在第 3 步就放行，使定时任务能执行受信写操作（Phase 1 无法做到）。

## 6. 事件

新增 `ApprovalAutoApprovedEvent(approval_id, tool_name, arguments, reason)`，加入 `RuntimeEvent` 联合。Gateway SSE 序列化为 `approval_auto_approved`。前端收到后显示绿色 toast，让用户知道某操作被规则/模式自动放行（而非静默绕过）。`ApprovalRequiredEvent` 不变。

## 7. Gateway 端点

- `GET /permissions` -> `{mode, valid_modes, allow[], deny[]}`（含 session 规则）。
- `PUT /permissions/mode` body `{mode}` -> 切换（会话级，不持久化）。
- `POST /approvals/rules` body `{kind, tool, pattern, scope}` -> 加 allow/deny 规则；persistent 写盘。
- 既有 `/approvals`（list/get/approve/reject）不变；reject 现承载真实 reason（Phase 1）。

## 8. 数据模型

`ApprovalRequest` 新增 `resolved_by: str`（默认 `""`），`toDict/fromDict` 向后兼容（旧记录 `resolved_by=""`）。`status` 取值不变（pending/approved/rejected/expired/executed）。mode 快照未存（Phase 3 历史面板再考虑）。

## 9. 模式与规则的作用域（当前限制）

- **模式为进程级（全局）**：多 session 共享一个 `ApprovalManager` 单例。UI 切换是会话级覆盖、不写回 config（重启回 config 的 mode）。per-session 模式留作后续。
- **session 规则实为进程级内存**：重启清，不绑特定 session（不随 session 删除而清）。真正按 session 生命周期清理留作后续。
- `auto` 模式无沙箱；deny 规则作安全兜底。

## 10. 不变项

`ApprovalStore` 持久化、`safety_level` 分级、`create_download` 免审批、超时机制、Phase 1 的拒绝原因端到端、CLI 审批、skill 阻塞审批门--均保留。
