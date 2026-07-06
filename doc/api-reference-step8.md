# SJTUClaw API Reference —— Step 8

## agent.workspace.workspace

### `Workspace`

```python
class Workspace:
    def __init__(self, root_path: Path, workspace_id: str | None = None) -> None
    workspace_id: str
    root_path: Path
    created_at: datetime
```

## agent.workspace.path_resolver

### `PathResolver`

```python
class PathResolver:
    def __init__(self, workspace_root: Path) -> None
    def resolve(self, relative_path: str) -> Path    # 抛 PathResolverError 若逃逸
    def validate(self, path: Path) -> bool           # 检查绝对路径是否在 workspace 内
```

## agent.workspace.workspace_manager

### `WorkspaceManager`

```python
class WorkspaceManager:
    def __init__(self) -> None
    def setWorkspace(self, session_id: str) -> Workspace
    def getWorkspace(self, session_id: str) -> Workspace | None
    def getResolver(self, session_id: str) -> PathResolver | None
    def deleteWorkspace(self, session_id: str) -> None
```

## agent.approval.approval

### `ApprovalRequest`

```python
class ApprovalRequest:
    approval_id: str       # UUID
    session_id: str
    tool_call_id: str
    tool_name: str
    arguments: dict
    status: str            # pending | approved | rejected | expired
    created_at: datetime
    def toDict(self) -> dict
    @classmethod def fromDict(cls, data: dict) -> ApprovalRequest
```

## agent.approval.approval_manager

### `ApprovalManager`

```python
class ApprovalManager:
    def __init__(self) -> None
    interactive: bool          # True=CLI同步, False=Gateway异步
    def requiresApproval(self, tool_name: str) -> bool
    def createApproval(self, session_id, tool_call_id, tool_name, arguments) -> ApprovalRequest
    def approve(self, approval_id: str) -> ApprovalRequest | None
    def reject(self, approval_id: str) -> ApprovalRequest | None
    def get(self, approval_id: str) -> ApprovalRequest | None
    def listPending(self) -> list[ApprovalRequest]
```

## agent.approval.approval_store

### `ApprovalStore`

```python
class ApprovalStore:
    def save(self, approval: ApprovalRequest) -> None
    def load(self, approval_id: str) -> ApprovalRequest | None
    def delete(self, approval_id: str) -> None
    def listPending(self) -> list[ApprovalRequest]
```

## agent.tools.workspace_tools

### `SetWorkspaceTool`
Tool name: `set_workspace` — 创建工作目录（无需审批）

### `GetWorkspaceTool`
Tool name: `get_workspace` — 获取工作目录路径（无需审批）

### `UpdateFileTool`
Tool name: `update_file` — 创建/覆盖/追加文件（需审批）
- Parameters: `path` (str), `content` (str), `operation` ("create"/"overwrite"/"append")
- 自动创建父目录
- 路径经过 PathResolver 安全校验

### `ShellTool`
Tool name: `run_command` — 执行 Shell 命令（需审批）
- Parameters: `command` (str), `timeout` (int, 默认 30)
- cwd 严格位于 workspace 内
- 返回 stdout/stderr/exit_code

### `DownloadTool`
Tool name: `create_download` — 注册文件下载（无需审批）
- Parameters: `path` (str)
- 返回 download_id

## CLI 命令

| 命令 | 说明 |
|------|------|
| `/approval list` | 列出所有待审批项 |
| `/approval approve <id>` | 批准审批 |
| `/approval reject <id>` | 拒绝审批 |
