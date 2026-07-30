# Architecture: Configurable Per-Platform Shell

## Overview

The shell used by `new_shell` / `run_command` (Session tools, README §8.3) is no
longer hardcoded to `bash`. It is a Runtime config field, resolved to a real
executable discovered on the host, with per-platform family support:

| Platform | Candidates | Family |
|---|---|---|
| Linux / macOS | `bash`, `zsh`, `sh`, `dash`, `fish` + `/etc/shells` | posix |
| Windows | `cmd.exe` (always), `powershell.exe`, `pwsh.exe` (PS7) | cmd / powershell |

This is the ShellRunner platform abstraction that the Step 8 adversarial audit
deferred (commit `6d1b164`: "RunCommandTool hardcodes bash … refactor is
invasive for no current-platform benefit"). It is now implemented.

## Module layout

```
agent/shell/ShellProfiles.py   # leaf module: discovery + ShellProfile families
agent/shell/__init__.py        # re-exports
agent/context/RuntimeConfig.py # validates the optional `shell` field
agent/tools/WorkspaceTools.py  # ShellManager uses a ShellProfile
gateway/ConfigRouter.py        # /config/runtime (shell field) + /config/shells
app/runtime/__init__.py        # buildRuntime wiring + reloadShell()
app/webgui/app.jsx             # Runtime tab shell selector (input + datalist)
```

`agent/shell/ShellProfiles.py` is a **leaf**: it has no in-agent imports, so it
is safe to depend on from both `agent.context` (RuntimeConfig validation) and
`agent.tools` (ShellManager execution) without creating an import cycle.

## ShellProfile abstraction

Each family encapsulates its own env-restore / env-capture / invocation mechanics.
The wrapper script is written to a file (`data/shells/<sid>/wrapper<suffix>`)
and executed via `invocation(wrapper_path)` so each family controls its own
quoting and script-file semantics.

### PosixShellProfile (bash / zsh / sh / dash / fish)
- env file: `env.sh`; wrapper: `wrapper.sh`
- restore: `. "env.sh" 2>/dev/null` (POSIX dot-source)
- capture: `export -p > env.sh` (POSIX-portable; bash emits `declare -x`, dash
  emits `export VAR=...` - both re-sourceable by the *same* shell, which is
  guaranteed since the executable is fixed per runtime)
- cwd: `pwd > cwd`; exit: `exit $__ec`
- invocation: `[exe, wrapper.sh]`
- `emptyEnvContent`: `""`

> Ported from the original bash-specific script. `export -p` replaces
> `declare -px` so `sh`/`dash` round-trip correctly.

### CmdShellProfile (cmd.exe)
- env file: `env.bat`; wrapper: `wrapper.bat`
- restore: `call "env.bat" 2>nul`
- capture: `set > env.raw`, then `finalizeEnv` rewrites it as `@set "K=V"` lines
  into `env.bat` for the next run (cmd's `set` output is not directly sourceable)
- cwd: `cd > cwd`; exit: `set __ec=%errorlevel%` … `exit /b %__ec%`
- invocation: `[exe, "/c", wrapper.bat]`

### PowerShellProfile (powershell.exe / pwsh)
- env file: `env.json`; wrapper: `wrapper.ps1`
- restore: read JSON, `Set-Item -Path env:K -Value V` per property
- capture: `Get-ChildItem env:` -> `[PSCustomObject]@{Name;Value}` ->
  `ConvertTo-Json` -> `env.json` (avoids the quoting hell of emitting
  `Set-Item` lines with value escaping)
- cwd: `(Get-Location).Path`; exit: `$LASTEXITCODE` (0 for non-native success)
- invocation: `[exe, "-NoProfile", "-File", wrapper.ps1]`
- `emptyEnvContent`: `{}`

## Discovery

`discoverShells()` probes the current platform:
- **posix**: `shutil.which()` over `bash, zsh, sh, dash, fish`, then merges any
  extra login-shell names from `/etc/shells`.
- **nt**: `cmd.exe` is always present at `%SystemRoot%\System32\cmd.exe`;
  `powershell` / `pwsh` via `shutil.which`.

`defaultShell()`: posix prefers `bash` then `zsh`/`sh`/`dash`; nt prefers
`powershell` / `pwsh` / `cmd`.

`resolveShell(name)`: `None` -> default; a known name -> its profile; an unknown
name -> `ShellNotFoundError` (surfaced as `RuntimeConfigError` by RuntimeConfig).

## RuntimeConfig integration

`config/runtime.json` gains an optional `shell` field:
```json
{ "...": "...", "shell": "bash" }
```
- Absent / null -> auto-discover the platform default.
- Present -> must be a non-empty string naming a shell actually installed on this
  platform (probed via `isShellAvailable`). A misconfigured shell raises
  `RuntimeConfigError` at load time (fail-fast, no silent fallback), per the
  project's strict-config rule.

`RuntimeConfig.shell` is a property (accessed without parentheses, like the
other fields).

## ShellManager

`ShellManager(shell_name=None)` resolves a `ShellProfile` at construction. Per-
session state (cwd, env) persists under `data/shells/<session_id>/` with
family-correct file suffixes; lazy restore on restart works as before.

Key methods:
- `runCommand(state, command, timeout)` -> `(stdout, stderr, exit_code, new_cwd,
  timed_out)`: writes the wrapper, runs the profile's invocation, parses cwd,
  calls `finalizeEnv`. The tool validates the workspace cwd boundary before/after.
- `setShell(name)`: re-resolve the profile at runtime (after a config change).
  **Clears all per-session shell state** because env files are not portable
  across families (a bash `env.sh` cannot be sourced by cmd/PowerShell); active
  sessions must call `new_shell` again.
- `configuredShell()`, `shellFamily()`, `availableShells()` for UI.

`NewShellTool` / `RunCommandTool` constructor signatures are unchanged
(`(workspace_manager, shell_manager)`); only `ShellManager` construction gained
an optional `shell_name`.

## Wiring

- `buildRuntime()`: `_shell_manager = ShellManager(rc.shell)`.
- `reloadShell()` (mirrors `reloadModels`): `getRuntimeConfig().reload()` +
  `getShellManager().setShell(getRuntimeConfig().shell)`.
- `buildGatewayApp` passes `shell_reloader=reloadShell` to `createGatewayApp` ->
  `ConfigRouter`.
- `ConfigRouter`: `PUT /config/runtime` writes the file, reloads RuntimeConfig
  (raising -> HTTP 400 with detail), and on a shell change calls `shell_reloader`.
  `GET /config/shells` returns the discovered shells for the UI selector.

## Web GUI

`RuntimeTab` (app.jsx) fetches `/config/shells` and renders a shell field as
`<input list="shell-list">` + `<datalist>` (browser-native completion = "选项
补全"). Empty input is normalized to `null` (auto) before saving. Save failures
surface the 400 detail. Only Session-mode uses shell tools; Chat (used by the
desktop pet and Feishu) has no shell, so no pet UI was added.

## Trade-offs / risks

- POSIX is fully exercised on Linux; cmd/PowerShell are correct-by-construction
  with unit-test assertions on wrapper content, but not runtime-tested (no
  Windows host). PowerShell env uses a JSON round-trip specifically to avoid
  fragile value quoting.
- Switching shell at runtime resets active shells (documented).
- `shell` is optional; existing `runtime.json` files keep working unchanged.
