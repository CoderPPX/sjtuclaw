# Architecture — Approval Phase 1（README 合规修复）

> 对应 `doc/progress.md`「Approval 完善 Phase 1」。本文描述 Phase 1 后 approval 子系统的结构与数据流。

## 1. 范围

Phase 1 只修复三处与 README 不合规的点，不改变 approval 的整体架构：

| 合规点 | README | 改动 |
|--------|--------|------|
| 拒绝原因进入 agent loop | §8.5 | runtime 把 `approval.reason` 写入 `ToolResult`；WebGUI 收集真实 reason |
| CLI 也能审批 | §8.6 | `buildRuntime(interactive=True)` + 最小 REPL（`app/cli/`） |
| 自主 skill 使用需 approval | §9.4 | `select_skill` 经 `_gateSkillUse` 阻塞审批门 |

审批模式（ask/accept_edits/plan/auto）、allowlist、diff 预览、沙箱均**不在** Phase 1。

## 2. 组件关系（未变）

```
入口层
  ├─ app/webserver  ─┐
  ├─ app/webgui     ─┤  buildRuntime(interactive=False)
  └─ app/cli (新)   ─┘  buildRuntime(interactive=True)
        │
        ▼
AgentRuntime.run / runStream  ── agent loop
        │  写/shell 工具 → _executeWithApproval
        │  select_skill  → _gateSkillUse (新)
        ▼
ApprovalManager  ── ApprovalStore (data/approvals/*.json)
        ▲
Gateway /approvals  ←── WebGUI banner (approve / reject-with-reason)
```

入口层差异：Web/Gateway 走 `interactive=False`（approval 异步 pending，靠 `/approvals` API 决策、`waitForDecision` 阻塞 agent loop）；CLI 走 `interactive=True`（`createApproval` 内 `input()` 同步决策）。

## 3. 决策流（write/shell 工具）

`_executeWithApproval(session_id, tc, conversation, on_event)`：

1. 查 `ToolDefinition.safety_level`；`read_only` 直接执行。
2. `createApproval(...)` 创建请求。
3. 分支：
   - **CLI（interactive）**：`createApproval` 内已 `input()` 同步置 approved/rejected（含 reason）。
   - **Web（非 interactive + on_event）**：发 `ApprovalRequiredEvent`，`waitForDecision` 轮询直到用户经 `/approvals/{id}/approve|reject` 决策或超时。
   - **Unattended（非 interactive + 无 on_event）**：fail-fast 返回错误 `ToolResult`。
4. approved → 执行 + `markExecuted`；否则返回 `ToolResult(is_error=True)`，**result 含 `approval.reason`**（Phase 1 修复）。

## 4. 决策流（自主 skill 使用，新）

`_gateSkillUse(session, tc, conversation, on_event)`，结构与 `_executeWithApproval` 对称：

1. `createApproval(tool_name="select_skill", arguments={skill_name, reason})`。
2. 同三分支决策（CLI `input()` / Web `ApprovalRequiredEvent`+`waitForDecision` / unattended deny）。
3. approved → `markExecuted` + `_handleSelectSkill`（加载 skill 上下文、记录 usage）。
4. 否则（拒绝/过期/unattended）→ `_skillDenied` 追加 `ToolResultMessage(is_error=True)`，content 含原因；**skill 不加载**，`session.selected_skill` 保持 None。

关键边界：
- 只门控**模型自主** `select_skill`。用户显式 `skill_name`（`_prepare` 中 `source="explicit"`）不经此门--用户已主动选择。
- unattended（scheduler / 非流式 `run`）下自主 skill 被阻断：无用户可通知，符合 §9.4 安全语义。
- 批准后仍走原 `_handleSelectSkill`，skill 加载语义不变（作用于下一轮 LLM 上下文）。

## 5. CLI 审批路径（新）

`app/cli/main.py` 是纯展示层 REPL：

- `buildRuntime(interactive=True)` → `ApprovalManager.interactive = True`。
- 会话需 workspace（`SessionManager.new` 要求已存在目录）：`--workspace` 或启动提示。
- 每行输入 → `runtime.run(session_id, line)`。run() 内部触发 `createApproval` 时，`input()` 在终端同步提问：
  - `_approvalPrompt` 按工具渲染可读摘要（命令 / skill 名+reason / 文件路径）。
  - 回答 `y/yes` → approved；其它 → rejected，并再 `input("Reason ...")` 收集原因（空则 `"rejected by user"`）。
- 命令：`/workspace <path>`（开新 session 切工作区，因 `Session.workspace_path` 不可变）、`/new`、`/exit`。

非 `prompts/cli.md` 的完整 Textual TUI；后者是独立大任务。

## 6. Web 拒绝原因流（Phase 1 修复）

WebGUI approval banner：

- 点 Reject → 展开 `ab-reason` 内联输入（Enter 确认 / Esc 取消）。
- `resolveApproval("reject", reason)` → `POST /approvals/{id}/reject` body `{reason: <真实或回退>}`。
- runtime `reject()` 把 reason 存入 `ApprovalRequest.reason`；`_executeWithApproval` 把它拼进 `ToolResult.result`，进入 session 历史，后续 LLM 可见。

## 7. 数据模型

`ApprovalRequest` 字段未变（`approval_id/session_id/tool_call_id/tool_name/arguments/status/created_at/reason`）。Phase 1 仅复用现有 `reason` 字段承载用户拒绝原因；`status` 新增隐式语义：自主 skill 批准后同样经 `markExecuted` 置 `executed`，无幽灵 pending。

## 8. 不变项

- `ApprovalStore` 持久化、`safety_level` 分级、`create_download` 免审批、`/approvals` 路由签名、超时机制--均未改。
- 显式 skill 加载路径（`_prepare`）未改。
