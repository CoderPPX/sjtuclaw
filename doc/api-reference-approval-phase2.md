# API Reference - Approval Phase 2

> 对应 `doc/progress.md`「Approval 完善 Phase 2」。列 Phase 2 新增/变更接口；Phase 1 接口见 `doc/api-reference-approval-phase1.md`，既有 step8 接口见 `doc/api-reference-step8.md`。

## agent.approval.PermissionsConfig（新模块）

```python
MODE_ASK = "ask"
MODE_ACCEPT_EDITS = "accept_edits"
MODE_PLAN = "plan"
MODE_AUTO = "auto"
VALID_MODES = (MODE_ASK, MODE_ACCEPT_EDITS, MODE_PLAN, MODE_AUTO)

SCOPE_PERSISTENT = "persistent"   # saved to config/permissions.json
SCOPE_SESSION = "session"          # in-memory only
VALID_SCOPES = (SCOPE_PERSISTENT, SCOPE_SESSION)

PERMISSIONS_PATH = Path("config/permissions.json")

class PermissionsConfigError(Exception): ...

@dataclass
class Rule:
    tool: str
    pattern: str
    scope: str = SCOPE_PERSISTENT
    def toDict(self) -> dict
    @classmethod
    def fromDict(cls, data: dict) -> "Rule"

@dataclass
class PermissionsConfig:
    mode: str = MODE_ASK
    allow: list[Rule] = field(default_factory=list)
    deny: list[Rule] = field(default_factory=list)
    timeout_seconds: int = 300
    def toDict(self) -> dict   # only persistent rules emitted

def loadPermissionsConfig(path: Path = PERMISSIONS_PATH) -> PermissionsConfig
def savePermissionsConfig(cfg: PermissionsConfig, path: Path = PERMISSIONS_PATH) -> None
```

`loadPermissionsConfig`：缺失 -> 默认（不报错）；存在但非法 -> `PermissionsConfigError`。
`savePermissionsConfig`：原子写 mode + persistent 规则（session 规则不写盘）；`OSError` 上抛。

## agent.approval.ApprovalManager

```python
class ApprovalManager:
    def __init__(
        self,
        timeout_seconds: int = 300,
        permissions_config: PermissionsConfig | None = None,
        config_path: Path = PERMISSIONS_PATH,
    ) -> None
```

**Phase 2 新增/变更：**

```python
    # Mode
    @property
    def permission_mode(self) -> str
    def setPermissionMode(self, mode: str) -> None          # raises ValueError on invalid

    # Rules
    def addAllowRule(self, tool: str, pattern: str, scope: str = SCOPE_PERSISTENT) -> Rule
    def addDenyRule(self, tool: str, pattern: str, scope: str = SCOPE_PERSISTENT) -> Rule
    def matchRule(self, tool_name: str, arguments: dict, rules: list[Rule]) -> Rule | None
    def permissionsSnapshot(self) -> dict   # {mode, valid_modes, allow[], deny[]}

    # Decision (Phase 2 entry point)
    def decide(
        self, session_id: str, tool_call_id: str, tool_name: str,
        arguments: dict[str, Any], safety: str,
    ) -> ApprovalRequest
```

- `addAllowRule/addDenyRule`：`scope=persistent` 时追加到 config 并写盘；`scope=session` 时仅内存。非法 tool/pattern/scope -> `ValueError`。
- `decide`：应用模式 + 规则；自动决策返回终态 approval（`resolved_by` 标来源），否则交 `createApproval`（CLI inline / Web pending）。
- `createApproval`/`approve`/`reject`/`expireDue` 现在 设置 `resolved_by`（`user` / `timeout`）。其余签名不变。

## agent.approval.ApprovalRequest

```python
@dataclass
class ApprovalRequest:
    # ... 既有字段 ...
    resolved_by: str = ""   # 新增: "" / "user" / "auto:rule" / "auto:mode" / "plan" / "deny" / "timeout"
```

`toDict`/`fromDict` 含 `resolved_by`，向后兼容（旧记录默认 `""`）。

## agent.runtime.StreamEvents

```python
@dataclass
class ApprovalAutoApprovedEvent:
    approval_id: str
    tool_name: str
    arguments: dict[str, Any]
    reason: str

RuntimeEvent = ( ... | ApprovalRequiredEvent | ApprovalAutoApprovedEvent )
```

## agent.runtime.AgentRuntime

**Phase 2 变更（内部方法）：**
- `_executeWithApproval` 与 `_gateSkillUse` 改调 `am.decide(...)`；自动批准发 `ApprovalAutoApprovedEvent`，自动拒绝返回含 reason 的 `ToolResult`，pending 走 Phase 1 的 CLI/Web/unattended 流程。签名不变。

## gateway.ApprovalRouter

```python
def createApprovalRouter(approval_manager: ApprovalManager) -> APIRouter
def createPermissionsRouter(approval_manager: ApprovalManager) -> APIRouter   # 新增
```

端点（Phase 2 新增）：

| 方法 | 路径 | body | 返回 |
|------|------|------|------|
| POST | `/approvals/rules` | `{kind:"allow"\|"deny", tool, pattern, scope:"persistent"\|"session"}` | `{ok, rule}`；非法 kind/scope/tool -> 400 |
| GET | `/permissions` | - | `{mode, valid_modes, allow[], deny[]}` |
| PUT | `/permissions/mode` | `{mode}` | `{mode, valid_modes, allow[], deny[]}`；非法 mode -> 400 |

既有 `/approvals`、`/approvals/{id}`、`/approvals/{id}/approve`、`/approvals/{id}/reject` 不变。

## gateway.GatewayServer

`_serializeEvent` 新增 `ApprovalAutoApprovedEvent` -> SSE `{type:"approval_auto_approved", approval_id, tool_name, arguments, reason}`。`createGatewayApp` 挂载 `createPermissionsRouter`。

## app.runtime

```python
def buildRuntime(interactive: bool = False) -> None
```

Phase 2：`buildRuntime` 调 `loadPermissionsConfig()` 注入 `ApprovalManager(permissions_config=...)`。签名不变。

## config/permissions.json（新，可选）

```json
{ "mode": "ask", "allow": [], "deny": [], "timeout_seconds": 300 }
```

规则对象：`{"tool": "run_command", "pattern": "git status", "scope": "persistent"}`。`pattern` 为 glob，按工具签名匹配（见 architecture-approval-phase2 §4）。

## app.webgui/index.html（前端，无 Python API）

Phase 2 变更点：
- topbar 模式 `<select>`（ask/accept_edits/plan/auto）-> `PUT /permissions/mode`。
- approval banner「Always allow」按钮（签名非空时显示）-> `POST /approvals/rules`（persistent）+ approve。
- `approval_auto_approved` SSE 事件 -> 绿色 `toast-ok`。
- 新增辅助：`signatureFor`/`loadPermissions`/`changeMode`/`alwaysAllow`/`showNotice`；状态 `permMode`/`notice`；样式 `.perm-mode`/`.toast-ok`/`.ab-always`。
