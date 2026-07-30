# SJTUClaw API Reference -- Step 8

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
    def resolve(self, relative_path: str) -> Path    # raises PathResolverError on escape
    def validate(self, path: Path) -> bool           # is an absolute path inside the workspace?
```

## agent.workspace.workspace_manager

### `WorkspaceManager`

```python
class WorkspaceManager:
    def __init__(self) -> None
    def bindWorkspace(self, session_id: str, root_path: str) -> Workspace
    def ensureBound(self, session_id: str, root_path: str) -> Workspace | None
    def getWorkspace(self, session_id: str) -> Workspace | None
    def getResolver(self, session_id: str) -> PathResolver | None
    def deleteWorkspace(self, session_id: str) -> None
```

> A session's workspace is bound once at creation and is immutable. There is
> no `set_workspace` tool by design (Workspace First).

## agent.approval.approval_request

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
    interactive: bool          # True=CLI sync, False=Gateway async
    def requiresApproval(self, tool_name: str) -> bool
    def createApproval(self, session_id, tool_call_id, tool_name, arguments) -> ApprovalRequest
    def approve(self, approval_id: str) -> ApprovalRequest | None
    def reject(self, approval_id: str) -> ApprovalRequest | None
    def get(self, approval_id: str) -> ApprovalRequest | None
    def listPending(self) -> list[ApprovalRequest]
```

Direct-execute (no approval) whitelist: `echo`, `get_workspace`,
`select_skill`, `read_file`, `search_file`, `create_download`. Everything
that writes to the workspace or runs a command requires approval:
`create_file`, `overwrite_file`, `edit_file`, `new_shell`, `run_command`,
`copy_attachment_to_workspace`.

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

All tools operate on the current session's bound workspace and resolve
paths through `PathResolver`. Mutating tools require approval.

### `GetWorkspaceTool`
Tool name: `get_workspace` -- workspace path (read-only, no approval).

### `ReadFileTool`
Tool name: `read_file` -- read a text file (no approval).
- Parameters: `path` (str), `max_bytes` (int, default 200000)
- PDF/DOCX/XLSX files are parsed into readable text via `DocumentParser` (when a
  parser is injected by `buildRuntime`); other files are UTF-8 decoded.
- Constructor: `ReadFileTool(workspace_manager, document_parser=None)` (parser
  optional for backward compatibility).

### `CreateFileTool`
Tool name: `create_file` -- create a new file; fails if it exists (approval).
- Parameters: `path` (str), `content` (str)
- Auto-creates parent directories.

### `OverwriteFileTool`
Tool name: `overwrite_file` -- replace a file's entire content (approval).
- Parameters: `path` (str), `content` (str)
- Creates the file if missing, replaces if present.

### `EditFileTool`
Tool name: `edit_file` -- surgical find/replace in an existing file (approval).
- Parameters: `path` (str), `old_string` (str), `new_string` (str), `replace_all` (bool, default false)
- `old_string` must be unique unless `replace_all=true`. Errors on empty or
  identical old/new, on not-found, and on non-unique match.

### `SearchFileTool`
Tool name: `search_file` -- grep workspace contents (no approval).
- Parameters: `pattern` (str), `regex` (bool), `glob` (str), `max_results` (int)

### `ShellManager` + `NewShellTool`
Tool name: `new_shell` -- start a fresh reusable shell in the workspace (approval).
- Closes any prior shell first. Initial cwd is the workspace root.

### `RunCommandTool`
Tool name: `run_command` -- run a command in the session's reusable shell (approval).
- Parameters: `command` (str), `timeout` (int, default 30)
- Requires `new_shell` first. cwd, exported env vars and source results
  persist across calls. cwd is validated before and after each command; if
  it escapes the workspace the shell is terminated.
- Returns: `exit_code`, `cwd`, `stdout`, `stderr`, timeout flag, truncated flag.

### `CopyAttachmentTool`
Tool name: `copy_attachment_to_workspace` -- copy a session attachment into the workspace (approval).
- Parameters: `attachment_id` (str), `target_path` (str)
- Only reads the current session's attachments (cross-session is impossible);
  target path is sandboxed via `PathResolver`.

### `DownloadTool`
Tool name: `create_download` -- register a workspace file for download (no approval).
- Parameters: `path` (str)
- Returns `download_id` and `filename`.

## CLI commands

| Command | Description |
|---------|-------------|
| `/approval list` | list pending approvals |
| `/approval approve <id>` | approve |
| `/approval reject <id>` | reject |

## Gateway HTTP API (Step 8)

### Download

| Method | Path | Description |
|--------|------|-------------|
| GET | `/downloads` | list registered downloads (`[{download_id, filename, path}]`) |
| GET | `/downloads/{download_id}` | download a file registered via `create_download` (404 if unknown/missing) |

Files are registered by the `create_download` tool into a shared
`DownloadRegistry` (runtime singleton); the Gateway only serves ids the runtime
registered, never arbitrary paths.

### Approval

| Method | Path | Description |
|--------|------|-------------|
| GET | `/approvals` | list all approvals (pending/approved/rejected/expired) |
| GET | `/approvals/{id}` | get one approval |
| POST | `/approvals/{id}/approve` | approve |
| POST | `/approvals/{id}/reject` | reject; body `{"reason": "..."}` |

`ApprovalRequest` carries a `reason` field (set on reject). Pending approvals
older than `ApprovalManager.timeout_seconds` (default 300s) are lazily marked
`expired` when listed/queried. The Gateway only displays approvals and records
the user's decision; it never executes tools.
