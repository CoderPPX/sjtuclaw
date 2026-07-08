# SJTUClaw Architecture -- Step 8

## Overview

Step 8 implements Workspace, Advanced Tools and the Approval system. Every
tool that modifies the environment goes through `AgentRuntime ->
ApprovalManager -> ToolExecutor`. The workspace is bound once at session
creation and is immutable for the session's lifetime (Workspace First), so
there is no `set_workspace` tool.

## Architecture

```
User -> AgentRuntime
           |-- ToolCall -> ApprovalManager (approval check)
           |       |-- no approval (read_file, search_file, get_workspace,
           |       |     create_download, echo, select_skill) -> execute
           |       `-- approval (create_file, overwrite_file, edit_file,
           |             new_shell, run_command, copy_attachment_to_workspace)
           |             -> CLI input() / Gateway pending -> execute
           |-- ToolExecutor
           `-- WorkspaceManager (sandbox isolation)
                    `-- PathResolver (path safety: no `..`, no absolute, no symlink escape)
```

## Modules

```
agent/workspace/
+- Workspace.py            # Workspace data structure
+- WorkspaceManager.py     # immutable per-session binding
`- PathResolver.py         # path sandbox

agent/approval/
+- ApprovalRequest.py      # ApprovalRequest data structure
+- ApprovalManager.py      # sync (CLI) / async (Gateway) approval
`- ApprovalStore.py        # JSON persistence (pending approvals survive restart)

agent/tools/
`- WorkspaceTools.py       # GetWorkspace, ReadFile, CreateFile, OverwriteFile,
                           # EditFile, SearchFile, ShellManager+NewShell,
                           # RunCommand, CopyAttachment, Download
```

## Key designs

### PathResolver (sandbox)
- Rejects empty / absolute paths.
- Rejects `..` traversal.
- Rejects symlink escape.
- Every file tool funnels through it.

### ShellManager (reusable shell, README §8.3)
- One shell per session; `new_shell` closes any prior shell and starts fresh
  with cwd = workspace root.
- `run_command` reuses the shell: cwd, exported env vars and source results
  persist between calls (state is saved to small files under
  `data/shells/<session_id>/` and re-sourced each call).
- cwd is validated before AND after every command; if it leaves the
  workspace the shell is terminated and an error is returned.
- `run_command` without a prior `new_shell` returns a clear error.

### CopyAttachmentTool (README §8.1.6)
- Copies an attachment uploaded to the current session into the workspace.
- `AttachmentStore.getPath` only looks inside the session's own attachment
  directory, so cross-session access is impossible by construction.
- Target path is sandboxed via `PathResolver`.

### ApprovalManager
- CLI mode: synchronous `input("[y/N]")`.
- Gateway mode: saves pending, returns; external API drives approve/reject.
  In non-interactive mode a pending record is created and the tool then
  executes (the gateway never blocks on approval).
- Direct-execute whitelist: `echo`, `get_workspace`, `select_skill`,
  `read_file`, `search_file`, `create_download`.
- Approvals persist to `data/approvals/` and are restored on restart.

### Approval flow
```
LLM -> ToolCall -> ApprovalManager.requiresApproval()
  |-- false -> ToolExecutor.execute()
  `-- true  -> ApprovalManager.createApproval()
       |-- CLI: input("Approve? [y/N]")
       `-- Gateway: pending -> execute (no block) / external API approve|reject
       |-- approved -> ToolExecutor.execute()
       `-- rejected -> ToolResult(is_error=True)
```

## Wiring

- `AttachmentStore`/`AttachmentIndex` are runtime singletons
  (`getAttachmentStore()`/`getAttachmentIndex()`), shared between the
  Gateway (upload) and `CopyAttachmentTool` (copy) so the tool reads the
  exact store uploads land in.
- `ShellManager` is a runtime singleton shared by `NewShellTool` and
  `RunCommandTool`.
- `app/webserver/server.py` and `app/webgui/DesktopApp.py` both reuse the
  runtime singletons instead of constructing their own attachment stores.

## Dependencies

```
AgentRuntime -> ApprovalManager -> ToolExecutor -> Tool -> WorkspaceManager
                                       |
                                  PathResolver
```

- Tools do not know about ApprovalManager.
- ApprovalManager does not execute tools.
- WorkspaceManager does not do file operations.
