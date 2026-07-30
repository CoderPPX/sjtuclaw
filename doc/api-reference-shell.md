# API Reference: Configurable Shell

Public surface added/changed for the per-platform configurable shell.

## `agent.shell` package

### `DiscoveredShell` (dataclass)
```python
@dataclass
class DiscoveredShell:
    name: str            # "bash", "zsh", "cmd", "pwsh", ...
    path: str            # absolute executable path
    family: ShellFamily  # "posix" | "cmd" | "powershell"
    version: str = ""
```

### `ShellFamily`
`Literal["posix", "cmd", "powershell"]`

### `ShellProfile` (ABC)
```python
class ShellProfile(ABC):
    family: ShellFamily
    envFileSuffix: str   # ".sh" | ".bat" | ".json"
    wrapperSuffix: str   # ".sh" | ".bat" | ".ps1"
    executable: str      # set in __init__

    def buildWrapper(self, command: str, env_file: Path, cwd_file: Path) -> str: ...
    def invocation(self, wrapper_path: Path) -> list[str]: ...
    def parseCwd(self, text: str) -> str: ...
    def emptyEnvContent(self) -> str: ...
    def finalizeEnv(self, env_file: Path) -> None: ...  # default no-op
    @property
    def name(self) -> str: ...   # Path(executable).name
```

### Concrete profiles
- `PosixShellProfile(executable)` - `family="posix"`, env `.sh`, restore `. file`,
  capture `export -p`.
- `CmdShellProfile(executable)` - `family="cmd"`, env `.bat`, restore `call`,
  capture `set > .raw` + `finalizeEnv` transform.
- `PowerShellProfile(executable)` - `family="powershell"`, env `.json`, JSON
  round-trip via `ConvertTo/From-Json`.

### Discovery & resolution
```python
def discoverShells() -> list[DiscoveredShell]
def defaultShell() -> DiscoveredShell               # raises ShellNotFoundError if none
def isShellAvailable(name: str) -> bool
def resolveShell(name: str | None) -> ShellProfile  # None -> default; unknown -> ShellNotFoundError
```

### Exceptions
```python
class ShellNotFoundError(Exception): ...
```

## `agent.context.RuntimeConfig.RuntimeConfig`

New optional field:
```python
@property
def shell(self) -> str | None
```
- `None` when `runtime.json` omits `shell` (auto-discovery).
- A verified-installed shell name when set.
- Construction raises `RuntimeConfigError` if `shell` is present but not a
  non-empty string naming an installed shell.

`reload()` re-reads `runtime.json` and re-validates `shell`.

## `agent.tools.WorkspaceTools.ShellManager`

```python
class ShellManager:
    def __init__(self, shell_name: str | None = None) -> None: ...

    # introspection (UI)
    def configuredShell(self) -> str            # display name, e.g. "bash"
    def shellFamily(self) -> ShellFamily
    def availableShells(self) -> list[DiscoveredShell]

    # runtime re-config (after config reload)
    def setShell(self, shell_name: str | None) -> str
        # Re-resolve profile; clears all per-session shells (env files are not
        # portable across families). Returns the resolved display name.
        # Raises ShellNotFoundError if shell_name is unknown.

    # per-session lifecycle (unchanged interface)
    def has(self, session_id: str) -> bool
    def get(self, session_id: str) -> ShellState | None      # lazy restore
    def start(self, session_id: str, cwd: Path) -> ShellState
    def updateCwd(self, session_id: str, cwd: Path) -> None
    def close(self, session_id: str) -> None
    def deleteForSession(self, session_id: str) -> None

    # execution
    def runCommand(self, state: ShellState, command: str, timeout: int)
        -> tuple[str, str, int, Path, bool]
        # (stdout, stderr, exit_code, new_cwd, timed_out)
```

`NewShellTool` / `RunCommandTool` constructors are unchanged:
`(workspace_manager, shell_manager)`.

## `app.runtime` (runtime bridge)

```python
def reloadShell() -> str
    # Re-read config/runtime.json and re-resolve the active shell.
    # Returns the resolved shell display name. Existing per-session shells are
    # reset by ShellManager.setShell.
```

`buildRuntime()` now constructs `_shell_manager = ShellManager(rc.shell)`.
`buildGatewayApp()` passes `shell_reloader=reloadShell`.

## `gateway.ConfigRouter`

### `RuntimeConfigPayload` (Pydantic)
```python
class RuntimeConfigPayload(BaseModel):
    context_compaction_threshold: int = 4000
    keep_recent_turns: int = 8
    max_tool_calls_per_turn: int = 5
    shell: str | None = None
```

### `ShellOption` (Pydantic)
```python
class ShellOption(BaseModel):
    name: str
    path: str
    family: str
    version: str = ""
```

### Endpoints
| Method | Path | Description |
|---|---|---|
| `GET` | `/config/runtime` | Current runtime config (incl. `shell`). |
| `PUT` | `/config/runtime` | Write runtime config; reloads RuntimeConfig (400 + detail on bad shell); calls `shell_reloader` on a shell change. |
| `GET` | `/config/shells` | Shells discovered on this host: `[{name, path, family, version}]`. |

`ConfigRouter.__init__` gained `shell_reloader: Any = None`.

## `gateway.GatewayServer`

`createGatewayApp(...)` gained `shell_reloader: Any = None`, forwarded to
`ConfigRouter`.

## Config file

`config/runtime.json` (optional `shell` field):
```json
{
  "context_compaction_threshold": 4000,
  "keep_recent_turns": 8,
  "max_tool_calls_per_turn": 5,
  "shell": "bash"
}
```
Omit `shell` (or set null) for platform auto-discovery.
