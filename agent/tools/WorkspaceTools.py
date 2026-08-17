"""Workspace tools - all operate on the current session's bound workspace.

Every tool resolves paths through the session's PathResolver, so file access
is sandboxed to the directory chosen at session creation. There is no
set_workspace tool: a session's workspace is immutable for its lifetime.

Implements the Step 8 tool set (README §8.1-§8.3):
  - File tools:  read_file, create_file, overwrite_file, edit_file, search_file
  - Shell tools: new_shell, run_command  (stateful, reusable shell per session)
  - Attachment:  copy_attachment_to_workspace
  - Misc:        get_workspace, create_download
"""

from __future__ import annotations

import fnmatch
import asyncio
import os
import re
import signal
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from agent.shell import (
    DiscoveredShell,
    ShellFamily,
    ShellProfile,
    discoverShells,
    resolveShell,
)
from agent.tools.Tool import Tool
from agent.tools.ToolDefinition import ToolDefinition
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolResult import ToolResult
from agent.workspace.WorkspaceManager import WorkspaceManager
from agent.workspace.PathResolver import PathResolverError
from agent.documents.DocumentParser import DocumentParseError, DocumentParser, ParsedDocument

if TYPE_CHECKING:
    from agent.attachments.AttachmentService import AttachmentService
    from agent.tools.DownloadSink import DownloadSink


_SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "dist",
              "build", ".mypy_cache", ".pytest_cache", ".tox", "target"}
_BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".pdf",
               ".zip", ".gz", ".tar", ".tgz", ".7z", ".rar", ".mp3", ".mp4",
               ".mov", ".avi", ".mkv", ".woff", ".woff2", ".ttf", ".otf", ".eot",
               ".class", ".so", ".dll", ".exe", ".bin", ".pyc", ".db", ".sqlite",
               ".lock", ".min.js", ".min.css"}

# Structured documents that read_file / read_attachment parse via DocumentParser
# instead of decoding raw bytes (which would yield garbage for binary formats).
_DOCUMENT_EXT = {".pdf", ".docx", ".xlsx"}


def _isDocument(filename: str, mime_type: str) -> bool:
    """True if the file is a structured document DocumentParser can parse."""
    if Path(filename).suffix.lower() in _DOCUMENT_EXT:
        return True
    return (
        mime_type == "application/pdf"
        or mime_type.endswith("wordprocessingml.document")
        or mime_type.endswith("spreadsheetml.sheet")
    )


def _formatParsedDocument(parsed: ParsedDocument, max_bytes: int) -> str:
    """Render a ParsedDocument as page-marked text, capped to max_bytes chars."""
    text = parsed.text
    if len(text) > max_bytes:
        text = text[:max_bytes] + f"\n...[truncated, {len(text) - max_bytes} more chars]"
    return text

# Per-command output cap (stdout + stderr are capped independently).
_OUTPUT_CAP = 10000

# Shell state lives under this directory, one folder per session.
_SHELLS_ROOT = Path("data/shells")


def _noWorkspace(tool_call: ToolCall, tool_name: str) -> ToolResult:
    return ToolResult(
        tool_call_id=tool_call.toolCallId,
        tool_name=tool_name,
        result="No workspace bound to this session.",
        is_error=True,
    )


def _err(tool_call: ToolCall, tool_name: str, message: str) -> ToolResult:
    return ToolResult(
        tool_call_id=tool_call.toolCallId,
        tool_name=tool_name,
        result=message,
        is_error=True,
    )


# ── Workspace read-out ──────────────────────────────────────────────────────


class GetWorkspaceTool(Tool):
    """Get the current workspace path (read-only)."""

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._wm: WorkspaceManager = workspace_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="get_workspace",
            description="Get the absolute path of the current session's workspace directory",
            parameters={"type": "object", "properties": {}},
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        ws = self._wm.getWorkspace(tool_call.sessionId)
        if ws is None:
            return _noWorkspace(tool_call, "get_workspace")
        return ToolResult(
            tool_call_id=tool_call.toolCallId,
            tool_name="get_workspace",
            result=str(ws.rootPath),
        )


class CurrentTimeTool(Tool):
    """Return the current date and time (read-only, no workspace needed)."""

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="current_time",
            description="Get the current date and time in ISO 8601 format",
            parameters={"type": "object", "properties": {}},
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        now = datetime.now().astimezone()
        return ToolResult(
            tool_call_id=tool_call.toolCallId,
            tool_name="current_time",
            result=now.isoformat(),
        )


class ListDirTool(Tool):
    """List entries in a workspace directory (read-only)."""

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._wm: WorkspaceManager = workspace_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="list_dir",
            description="List entries in a workspace directory (default: workspace root)",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative directory path inside the workspace (default: root)"},
                },
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        args = tool_call.arguments
        path_str = str(args.get("path", "") or "")

        ws = self._wm.getWorkspace(tool_call.sessionId)
        if ws is None:
            return _noWorkspace(tool_call, "list_dir")
        if path_str:
            resolver = self._wm.getResolver(tool_call.sessionId)
            if resolver is None:
                return _noWorkspace(tool_call, "list_dir")
            try:
                target = resolver.resolve(path_str)
            except PathResolverError as e:
                return _err(tool_call, "list_dir", str(e))
        else:
            target = ws.rootPath
        if not target.exists():
            return _err(tool_call, "list_dir", f"Not found: {path_str}")
        if not target.is_dir():
            return _err(tool_call, "list_dir", f"Not a directory: {path_str}")
        try:
            entries = sorted(
                target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())
            )
        except OSError as e:
            return _err(tool_call, "list_dir", f"List failed: {e}")
        lines: list[str] = []
        for p in entries:
            kind = "dir" if p.is_dir() else "file"
            lines.append(f"{p.name}\t[{kind}]")
        result = "\n".join(lines) if lines else "(empty)"
        return ToolResult(
            tool_call_id=tool_call.toolCallId,
            tool_name="list_dir",
            result=result,
        )


# ── Read-only file tools ────────────────────────────────────────────────────


class ReadFileTool(Tool):
    """Read a text file from the session workspace."""

    def __init__(
        self,
        workspace_manager: WorkspaceManager,
        document_parser: DocumentParser | None = None,
    ) -> None:
        self._wm: WorkspaceManager = workspace_manager
        self._parser: DocumentParser | None = document_parser

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="read_file",
            description="Read a text file from the session workspace. PDF/DOCX/XLSX files are parsed into readable text instead of returning raw bytes.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path inside the workspace"},
                    "max_bytes": {"type": "integer", "description": "Maximum bytes to read (default 200000)"},
                },
                "required": ["path"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        args = tool_call.arguments
        path_str = str(args.get("path", ""))
        max_bytes = int(args.get("max_bytes", 200000) or 200000)

        resolver = self._wm.getResolver(tool_call.sessionId)
        if resolver is None:
            return _noWorkspace(tool_call, "read_file")
        try:
            resolved = resolver.resolve(path_str)
        except PathResolverError as e:
            return _err(tool_call, "read_file", str(e))
        if not resolved.is_file():
            return _err(tool_call, "read_file", f"Not a file: {path_str}")
        try:
            data = resolved.read_bytes()
        except OSError as e:
            return _err(tool_call, "read_file", f"Read failed: {e}")
        if self._parser is not None and _isDocument(path_str, ""):
            try:
                parsed = self._parser.parseAttachment(data, "", resolved.name)
            except DocumentParseError as e:
                return _err(tool_call, "read_file", f"Failed to parse {path_str}: {e}")
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="read_file",
                result=_formatParsedDocument(parsed, max_bytes),
            )
        text = data[:max_bytes].decode("utf-8", errors="replace")
        if len(data) > max_bytes:
            text += f"\n...[truncated, {len(data) - max_bytes} more bytes]"
        return ToolResult(
            tool_call_id=tool_call.toolCallId,
            tool_name="read_file",
            result=text,
        )


class SearchFileTool(Tool):
    """Search file contents in the session workspace for a pattern."""

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._wm: WorkspaceManager = workspace_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="search_file",
            description="Search file contents in the session workspace for a pattern (substring or regex)",
            parameters={
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Pattern to search for"},
                    "regex": {"type": "boolean", "description": "Treat pattern as a regular expression (default false)"},
                    "glob": {"type": "string", "description": "Filename filter, e.g. *.py (default *)"},
                    "max_results": {"type": "integer", "description": "Maximum matches to return (default 50)"},
                },
                "required": ["pattern"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        args = tool_call.arguments
        pattern = str(args.get("pattern", ""))
        is_regex = bool(args.get("regex", False))
        glob_pat = str(args.get("glob", "*") or "*")
        max_results = int(args.get("max_results", 50) or 50)

        ws = self._wm.getWorkspace(tool_call.sessionId)
        if ws is None:
            return _noWorkspace(tool_call, "search_file")
        root = ws.rootPath
        if not pattern:
            return _err(tool_call, "search_file", "Empty pattern.")
        if is_regex:
            try:
                rx = re.compile(pattern)
            except re.error as e:
                return _err(tool_call, "search_file", f"Invalid regex: {e}")

        matches: list[str] = []
        max_files = 10000
        files_scanned = 0
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            for fn in filenames:
                if not fnmatch.fnmatch(fn, glob_pat):
                    continue
                files_scanned += 1
                if files_scanned > max_files:
                    matches.append(f"...[stopped after scanning {max_files} files]")
                    break
                if Path(fn).suffix.lower() in _BINARY_EXT:
                    continue
                fp = Path(dirpath) / fn
                if fp.is_symlink():
                    continue
                try:
                    with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                        for i, line in enumerate(f, 1):
                            hit = (rx.search(line) is not None) if is_regex else (pattern in line)
                            if hit:
                                try:
                                    rel = fp.relative_to(root)
                                except ValueError:
                                    rel = fp
                                matches.append(f"{rel}:{i}: {line.rstrip()[:200]}")
                                if len(matches) >= max_results:
                                    break
                except OSError:
                    continue
                if len(matches) >= max_results:
                    break
            if len(matches) >= max_results or files_scanned > max_files:
                break
        if matches:
            result = "\n".join(matches)
            if len(matches) >= max_results:
                result += f"\n...[showing first {max_results} matches]"
        else:
            result = f"No matches for {pattern!r}."
        return ToolResult(
            tool_call_id=tool_call.toolCallId,
            tool_name="search_file",
            result=result,
        )


# ── Update tools (create / overwrite / edit) ────────────────────────────────
# README §8.2: must cover create, overwrite, edit. All require approval
# (not in the ApprovalManager direct-execute whitelist).


class CreateFileTool(Tool):
    """Create a new file in the workspace. Fails if the file already exists."""

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._wm: WorkspaceManager = workspace_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="create_file",
            safety_level="workspace_write",
            description="Create a new file in the session workspace. Fails if the file already exists; use overwrite_file to replace it.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path inside the workspace"},
                    "content": {"type": "string", "description": "Full file content"},
                },
                "required": ["path", "content"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        args = tool_call.arguments
        path_str = str(args.get("path", ""))
        content = str(args.get("content", ""))

        resolver = self._wm.getResolver(tool_call.sessionId)
        if resolver is None:
            return _noWorkspace(tool_call, "create_file")
        try:
            resolved = resolver.resolve(path_str)
        except PathResolverError as e:
            return _err(tool_call, "create_file", str(e))
        if resolved.exists():
            return _err(tool_call, "create_file",
                        f"File already exists: {path_str} (use overwrite_file or edit_file)")
        try:
            resolved.parent.mkdir(parents=True, exist_ok=True)
            resolved.write_text(content, encoding="utf-8")
        except OSError as e:
            return _err(tool_call, "create_file", f"File write failed: {e}")
        return ToolResult(
            tool_call_id=tool_call.toolCallId,
            tool_name="create_file",
            result=f"Created: {path_str}",
        )


class OverwriteFileTool(Tool):
    """Overwrite a file in the workspace (replace entire content)."""

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._wm: WorkspaceManager = workspace_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="overwrite_file",
            safety_level="workspace_write",
            description="Overwrite a file in the session workspace with new content, replacing it entirely.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path inside the workspace"},
                    "content": {"type": "string", "description": "Full new file content"},
                },
                "required": ["path", "content"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        args = tool_call.arguments
        path_str = str(args.get("path", ""))
        content = str(args.get("content", ""))

        resolver = self._wm.getResolver(tool_call.sessionId)
        if resolver is None:
            return _noWorkspace(tool_call, "overwrite_file")
        try:
            resolved = resolver.resolve(path_str)
        except PathResolverError as e:
            return _err(tool_call, "overwrite_file", str(e))
        existed = resolved.exists()
        try:
            resolved.parent.mkdir(parents=True, exist_ok=True)
            resolved.write_text(content, encoding="utf-8")
        except OSError as e:
            return _err(tool_call, "overwrite_file", f"File write failed: {e}")
        action = "Overwritten" if existed else "Created"
        return ToolResult(
            tool_call_id=tool_call.toolCallId,
            tool_name="overwrite_file",
            result=f"{action}: {path_str}",
        )


class EditFileTool(Tool):
    """Edit part of an existing file via find/replace.

    Finds ``old_string`` in the file and replaces it with ``new_string``. By
    default the match must be unique; pass ``replace_all`` to replace every
    occurrence. Mirrors the standard surgical-edit semantics.
    """

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._wm: WorkspaceManager = workspace_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="edit_file",
            safety_level="workspace_write",
            description="Edit part of an existing file by replacing old_string with new_string. old_string must be unique unless replace_all is true.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path inside the workspace"},
                    "old_string": {"type": "string", "description": "Exact text to find"},
                    "new_string": {"type": "string", "description": "Text to replace it with"},
                    "replace_all": {"type": "boolean", "description": "Replace every occurrence (default false)"},
                },
                "required": ["path", "old_string", "new_string"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        args = tool_call.arguments
        path_str = str(args.get("path", ""))
        old_string = str(args.get("old_string", ""))
        new_string = str(args.get("new_string", ""))
        replace_all = bool(args.get("replace_all", False))

        resolver = self._wm.getResolver(tool_call.sessionId)
        if resolver is None:
            return _noWorkspace(tool_call, "edit_file")
        try:
            resolved = resolver.resolve(path_str)
        except PathResolverError as e:
            return _err(tool_call, "edit_file", str(e))
        if not resolved.is_file():
            return _err(tool_call, "edit_file", f"Not a file: {path_str}")
        if not old_string:
            return _err(tool_call, "edit_file", "old_string must be non-empty.")
        if old_string == new_string:
            return _err(tool_call, "edit_file", "old_string and new_string are identical.")
        try:
            text = resolved.read_text(encoding="utf-8")
        except OSError as e:
            return _err(tool_call, "edit_file", f"Read failed: {e}")

        count = text.count(old_string)
        if count == 0:
            return _err(tool_call, "edit_file", f"old_string not found in {path_str}")
        if count > 1 and not replace_all:
            return _err(tool_call, "edit_file",
                        f"old_string is not unique ({count} matches) in {path_str}; "
                        "provide more context or set replace_all=true")

        if replace_all:
            new_text = text.replace(old_string, new_string)
            replaced = count
        else:
            new_text = text.replace(old_string, new_string, 1)
            replaced = 1

        try:
            resolved.write_text(new_text, encoding="utf-8")
        except OSError as e:
            return _err(tool_call, "edit_file", f"File write failed: {e}")
        return ToolResult(
            tool_call_id=tool_call.toolCallId,
            tool_name="edit_file",
            result=f"Edited: {path_str} (replaced {replaced} occurrence(s))",
        )


# ── Shell tools (new_shell + reusable run_command) ──────────────────────────
# README §8.3: new_shell starts a fresh shell (closing any prior one) with cwd
# in the workspace; run_command reuses it, preserving cwd, exported env vars
# and source results across calls. cwd is validated before and after every
# command; if it escapes the workspace the shell is terminated.


class ShellState:
    """Per-session shell state: cwd plus files that persist env and cwd."""

    def __init__(self, cwd: Path, env_file: Path, cwd_file: Path) -> None:
        self.cwd: Path = cwd
        self.env_file: Path = env_file
        self.cwd_file: Path = cwd_file


class ShellManager:
    """Tracks one reusable shell per session.

    The shell executable is configurable (config/runtime.json ``shell``); it is
    resolved at construction to a :class:`ShellProfile` that knows how to build
    the wrapper script and persist cwd + exported env for its shell family
    (posix / cmd / powershell). State (cwd, exported env, source results) is
    persisted to small files under ``data/shells/<session_id>/`` between
    run_command calls, so a fresh process per command still behaves like a
    continued shell session: the previous cwd is restored, exported variables
    are re-sourced, and the new cwd + env are captured after each command.
    """

    def __init__(self, shell_name: str | None = None) -> None:
        self._profile: ShellProfile = resolveShell(shell_name)
        self._shells: dict[str, ShellState] = {}

    def configuredShell(self) -> str:
        """Display name of the shell currently in use (e.g. ``bash``)."""
        return self._profile.name

    def shellFamily(self) -> ShellFamily:
        return self._profile.family

    def availableShells(self) -> list[DiscoveredShell]:
        """Shells discoverable on this platform (for UI selectors)."""
        return discoverShells()

    def setShell(self, shell_name: str | None) -> str:
        """Switch the active shell at runtime (called after config reload).

        Existing per-session shell state is discarded: env files are not
        portable across shell families (a bash ``env.sh`` cannot be sourced by
        cmd/PowerShell), so active sessions must call ``new_shell`` again.
        Returns the resolved shell display name.
        """
        self._profile = resolveShell(shell_name)
        self._shells.clear()
        if _SHELLS_ROOT.exists():
            shutil.rmtree(_SHELLS_ROOT, ignore_errors=True)
        return self._profile.name

    def has(self, session_id: str) -> bool:
        return session_id in self._shells

    def deleteForSession(self, session_id: str) -> None:
        """Remove a session's persisted shell state (cwd + env files)."""
        self._shells.pop(session_id, None)
        shell_dir = _SHELLS_ROOT / session_id
        if shell_dir.exists():
            shutil.rmtree(shell_dir, ignore_errors=True)

    def _envFile(self, shell_dir: Path) -> Path:
        return shell_dir / f"env{self._profile.envFileSuffix}"

    def get(self, session_id: str) -> ShellState | None:
        state = self._shells.get(session_id)
        if state is not None:
            return state
        # Lazy restore: reconstruct from persisted cwd/env files so the shell
        # survives a process restart (README §8.3). run_command then works
        # without a new_shell call, preserving the prior cwd + exported env.
        shell_dir = (_SHELLS_ROOT / session_id).resolve()
        cwd_file = shell_dir / "cwd"
        env_file = self._envFile(shell_dir)
        if cwd_file.exists():
            try:
                cwd = Path(cwd_file.read_text(encoding="utf-8").strip())
            except OSError:
                return None
            state = ShellState(cwd, env_file, cwd_file)
            self._shells[session_id] = state
            return state
        return None

    def start(self, session_id: str, cwd: Path) -> ShellState:
        """Start a fresh shell for a session, closing any existing one."""
        self.close(session_id)
        # Absolute paths so the shell subprocess (whose cwd is the workspace)
        # can always find env/cwd files regardless of the current directory.
        shell_dir = (_SHELLS_ROOT / session_id).resolve()
        shell_dir.mkdir(parents=True, exist_ok=True)
        env_file = self._envFile(shell_dir)
        cwd_file = shell_dir / "cwd"
        env_file.write_text(self._profile.emptyEnvContent(), encoding="utf-8")
        cwd_file.write_text(str(cwd), encoding="utf-8")
        state = ShellState(cwd, env_file, cwd_file)
        self._shells[session_id] = state
        return state

    def updateCwd(self, session_id: str, cwd: Path) -> None:
        state = self._shells.get(session_id)
        if state is not None:
            state.cwd = cwd
            try:
                state.cwd_file.write_text(str(cwd), encoding="utf-8")
            except OSError:
                pass

    def close(self, session_id: str) -> None:
        state = self._shells.pop(session_id, None)
        if state is not None:
            shutil.rmtree(state.env_file.parent, ignore_errors=True)

    def runCommand(
        self, state: ShellState, command: str, timeout: int
    ) -> tuple[str, str, int, Path, bool]:
        """Run *command* in the session shell.

        Restores persisted env, runs the command via the active profile's
        wrapper, then captures cwd + env for the next call. Returns
        ``(stdout, stderr, exit_code, new_cwd, timed_out)``. The caller is
        responsible for validating the cwd workspace boundary before/after.
        """
        shell_dir = state.env_file.parent
        wrapper_path = shell_dir / f"wrapper{self._profile.wrapperSuffix}"
        script = self._profile.buildWrapper(command, state.env_file, state.cwd_file)
        wrapper_path.write_text(script, encoding="utf-8")

        timed_out = False
        try:
            proc = subprocess.run(
                self._profile.invocation(wrapper_path),
                cwd=str(state.cwd),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            stdout: str = proc.stdout or ""
            stderr: str = proc.stderr or ""
            exit_code: int = proc.returncode
        except subprocess.TimeoutExpired as e:
            timed_out = True
            out = e.stdout or ""
            err = e.stderr or ""
            stdout = out.decode("utf-8", "replace") if isinstance(out, bytes) else out
            stderr = err.decode("utf-8", "replace") if isinstance(err, bytes) else err
            exit_code = -1

        try:
            new_cwd = Path(self._profile.parseCwd(
                state.cwd_file.read_text(encoding="utf-8", errors="replace")
            ))
        except OSError:
            new_cwd = state.cwd
        self._profile.finalizeEnv(state.env_file)
        return stdout, stderr, exit_code, new_cwd, timed_out

    async def runCommandAsync(
        self, state: ShellState, command: str, timeout: int
    ) -> tuple[str, str, int, Path, bool]:
        """Cancellation-aware subprocess variant for the PydanticAI tools."""
        shell_dir = state.env_file.parent
        wrapper_path = shell_dir / f"wrapper{self._profile.wrapperSuffix}"
        script = self._profile.buildWrapper(command, state.env_file, state.cwd_file)
        await asyncio.to_thread(wrapper_path.write_text, script, encoding="utf-8")

        argv = self._profile.invocation(wrapper_path)
        kwargs = {
            "cwd": str(state.cwd),
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
        }
        if os.name != "nt":
            kwargs["start_new_session"] = True
        process = await asyncio.create_subprocess_exec(*argv, **kwargs)
        timed_out = False

        async def stop_process() -> None:
            if process.returncode is not None:
                return
            try:
                if os.name != "nt":
                    os.killpg(process.pid, signal.SIGTERM)
                else:
                    process.terminate()
            except (ProcessLookupError, PermissionError):
                pass
            try:
                await asyncio.wait_for(process.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                try:
                    if os.name != "nt":
                        os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                except (ProcessLookupError, PermissionError):
                    pass
                await process.wait()

        try:
            raw_out, raw_err = await asyncio.wait_for(
                process.communicate(), timeout=timeout
            )
            stdout = raw_out.decode("utf-8", "replace") if isinstance(raw_out, bytes) else (raw_out or "")
            stderr = raw_err.decode("utf-8", "replace") if isinstance(raw_err, bytes) else (raw_err or "")
            exit_code = process.returncode
        except asyncio.TimeoutError:
            timed_out = True
            await stop_process()
            stdout = ""
            stderr = ""
            exit_code = -1
        except asyncio.CancelledError:
            await stop_process()
            raise

        try:
            new_cwd = Path(self._profile.parseCwd(
                await asyncio.to_thread(
                    state.cwd_file.read_text,
                    encoding="utf-8",
                    errors="replace",
                )
            ))
        except OSError:
            new_cwd = state.cwd
        await asyncio.to_thread(self._profile.finalizeEnv, state.env_file)
        return stdout, stderr, exit_code, new_cwd, timed_out


class NewShellTool(Tool):
    """Start a fresh reusable shell in the workspace."""

    def __init__(self, workspace_manager: WorkspaceManager, shell_manager: ShellManager) -> None:
        self._wm: WorkspaceManager = workspace_manager
        self._sm: ShellManager = shell_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="new_shell",
            safety_level="shell",
            description="Start a fresh shell in the session workspace. Any existing shell is closed first. Call this before run_command.",
            parameters={"type": "object", "properties": {}},
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        ws = self._wm.getWorkspace(tool_call.sessionId)
        if ws is None:
            return _noWorkspace(tool_call, "new_shell")
        state = self._sm.start(tool_call.sessionId, Path(ws.rootPath))
        return ToolResult(
            tool_call_id=tool_call.toolCallId,
            tool_name="new_shell",
            result=f"Shell started. cwd={state.cwd}",
        )


class RunCommandTool(Tool):
    """Run a command in the session's reusable shell."""

    def __init__(self, workspace_manager: WorkspaceManager, shell_manager: ShellManager) -> None:
        self._wm: WorkspaceManager = workspace_manager
        self._sm: ShellManager = shell_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="run_command",
            safety_level="shell",
            description="Run a shell command in the session's reusable shell. cwd, env vars and source results persist across calls. Call new_shell first.",
            parameters={
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to execute"},
                    "timeout": {"type": "integer", "description": "Timeout in seconds (default 30)"},
                },
                "required": ["command"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        args = tool_call.arguments
        command = str(args.get("command", ""))
        timeout = int(args.get("timeout", 30) or 30)

        ws = self._wm.getWorkspace(tool_call.sessionId)
        if ws is None:
            return _noWorkspace(tool_call, "run_command")
        resolver = self._wm.getResolver(tool_call.sessionId)
        state = self._sm.get(tool_call.sessionId)
        if state is None or resolver is None:
            return _err(tool_call, "run_command",
                        "No active shell. Call new_shell first.")

        # BEFORE: cwd must stay inside the workspace.
        if not resolver.validate(state.cwd):
            self._sm.close(tool_call.sessionId)
            return _err(tool_call, "run_command",
                        f"cwd is outside workspace: {state.cwd}. Shell terminated.")

        stdout, stderr, exit_code, new_cwd, timed_out = self._sm.runCommand(
            state, command, timeout
        )

        # AFTER: re-validate the workspace boundary.
        if not resolver.validate(new_cwd):
            self._sm.close(tool_call.sessionId)
            return _err(tool_call, "run_command",
                        f"cwd escaped workspace: {new_cwd}. Shell terminated.")
        self._sm.updateCwd(tool_call.sessionId, new_cwd)

        truncated = len(stdout) > _OUTPUT_CAP or len(stderr) > _OUTPUT_CAP
        parts = [f"exit_code={exit_code}", f"cwd={new_cwd}", "[stdout]", stdout[:_OUTPUT_CAP]]
        if stderr:
            parts += ["[stderr]", stderr[:_OUTPUT_CAP]]
        if timed_out:
            parts.append(f"[timed out after {timeout}s]")
        if truncated:
            parts.append("[output truncated]")
        return ToolResult(
            tool_call_id=tool_call.toolCallId,
            tool_name="run_command",
            result="\n".join(parts),
        )


# ── Attachment tool ─────────────────────────────────────────────────────────
# README §8.1.6-8.7: copy a current-session attachment into the workspace.


class CopyAttachmentTool(Tool):
    """Copy a session attachment into the workspace."""

    def __init__(self, workspace_manager: WorkspaceManager, attachment_service: "AttachmentService") -> None:
        self._wm: WorkspaceManager = workspace_manager
        self._service: "AttachmentService" = attachment_service

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="copy_attachment_to_workspace",
            safety_level="workspace_write",
            description="Copy an attachment uploaded to the current session into the workspace at a given relative path.",
            parameters={
                "type": "object",
                "properties": {
                    "attachment_id": {"type": "string", "description": "ID of the attachment to copy"},
                    "target_path": {"type": "string", "description": "Relative destination path inside the workspace"},
                },
                "required": ["attachment_id", "target_path"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        args = tool_call.arguments
        attachment_id = str(args.get("attachment_id", ""))
        target = str(args.get("target_path", ""))

        resolver = self._wm.getResolver(tool_call.sessionId)
        if resolver is None:
            return _noWorkspace(tool_call, "copy_attachment_to_workspace")
        if not attachment_id or not target:
            return _err(tool_call, "copy_attachment_to_workspace",
                        "attachment_id and target_path are required")

        # loadContent only reads this session's attachments (the store is
        # session-scoped), so cross-session access is impossible by construction.
        content = self._service.loadContent(tool_call.sessionId, attachment_id)
        if content is None:
            return _err(tool_call, "copy_attachment_to_workspace",
                        f"Attachment not found: {attachment_id}")
        try:
            resolved = resolver.resolve(target)
        except PathResolverError as e:
            return _err(tool_call, "copy_attachment_to_workspace", str(e))
        try:
            resolved.parent.mkdir(parents=True, exist_ok=True)
            resolved.write_bytes(content)
        except OSError as e:
            return _err(tool_call, "copy_attachment_to_workspace", f"Copy failed: {e}")
        return ToolResult(
            tool_call_id=tool_call.toolCallId,
            tool_name="copy_attachment_to_workspace",
            result=f"Copied: source_attachment={attachment_id}, target_path={target}",
        )


# ── Download ────────────────────────────────────────────────────────────────


class DownloadTool(Tool):
    """Register a workspace file for download via the Gateway."""

    def __init__(self, workspace_manager: WorkspaceManager, download_sink: "DownloadSink") -> None:
        self._wm: WorkspaceManager = workspace_manager
        self._registry: "DownloadSink" = download_sink

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="create_download",
            description="Register a workspace file for download",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path in workspace"},
                },
                "required": ["path"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        args = tool_call.arguments
        path_str = str(args.get("path", ""))

        resolver = self._wm.getResolver(tool_call.sessionId)
        if resolver is None:
            return _noWorkspace(tool_call, "create_download")
        try:
            resolved = resolver.resolve(path_str)
        except PathResolverError as e:
            return _err(tool_call, "create_download", str(e))
        if not resolved.exists():
            return _err(tool_call, "create_download", f"File not found: {path_str}")
        download_id = self._registry.register(resolved)
        return ToolResult(
            tool_call_id=tool_call.toolCallId,
            tool_name="create_download",
            result=f"Download ready: download_id={download_id}, filename={resolved.name}",
        )


# ── read_attachment ────────────────────────────────────────────────────────
_ATTACHMENT_TEXT_MIME = ("text/", "application/json", "application/xml",
                         "application/javascript", "application/x-yaml",
                         "application/x-sh")


def _isAttachmentText(mime_type: str) -> bool:
    return (any(mime_type.startswith(p) for p in _ATTACHMENT_TEXT_MIME)
            or mime_type.endswith("+xml") or mime_type.endswith("+json"))


class ReadAttachmentTool(Tool):
    """Read a session attachment's content by attachment_id.

    Source-agnostic and workspace-free (README §6.5): reads directly via the
    AttachmentService - no workspace binding, no approval (read_only). Text
    attachments return decoded content (capped); binary ones return a size/type
    summary and point the model at copy_attachment_to_workspace. This keeps the
    LLM from having to touch the workspace merely to read an upload.
    """

    def __init__(
        self,
        attachment_service: "AttachmentService",
        document_parser: DocumentParser | None = None,
    ) -> None:
        self._service: "AttachmentService" = attachment_service
        self._parser: DocumentParser | None = document_parser

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="read_attachment",
            description="Read a session attachment's content by attachment_id. Text attachments return decoded content; PDF/DOCX/XLSX are parsed into readable text; other binary ones return a size/type summary (use copy_attachment_to_workspace for those). No workspace required.",
            safety_level="read_only",
            parameters={
                "type": "object",
                "properties": {
                    "attachment_id": {"type": "string", "description": "ID of the attachment to read"},
                    "max_bytes": {"type": "integer", "description": "Maximum bytes to decode (default 200000)"},
                },
                "required": ["attachment_id"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        args = tool_call.arguments
        aid = str(args.get("attachment_id", ""))
        max_bytes = int(args.get("max_bytes", 200000) or 200000)
        if not aid:
            return _err(tool_call, "read_attachment", "attachment_id is required")

        att = self._service.get(tool_call.sessionId, aid)
        if att is None:
            return _err(tool_call, "read_attachment", f"Attachment not found: {aid}")
        content = self._service.loadContent(tool_call.sessionId, aid)
        if content is None:
            return _err(tool_call, "read_attachment", f"Attachment content missing: {aid}")

        header = f"[{att.filename} ({att.mime_type}, {att.size} bytes)"
        if self._parser is not None and _isDocument(att.filename, att.mime_type):
            try:
                parsed = self._parser.parseAttachment(content, att.mime_type, att.filename)
            except DocumentParseError as e:
                return ToolResult(
                    tool_call_id=tool_call.toolCallId,
                    tool_name="read_attachment",
                    result=header + f" - parse failed: {e}]",
                    is_error=True,
                )
            note = f" - parsed ({parsed.parser}, {parsed.page_count} pages)"
            if parsed.warnings:
                note += f"; warnings: {'; '.join(parsed.warnings)}"
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="read_attachment",
                result=header + note + "]\n" + _formatParsedDocument(parsed, max_bytes),
            )
        if _isAttachmentText(att.mime_type):
            text = content[:max_bytes].decode("utf-8", errors="replace")
            if len(content) > max_bytes:
                text += f"\n...[truncated, {len(content) - max_bytes} more bytes]"
            return ToolResult(
                tool_call_id=tool_call.toolCallId,
                tool_name="read_attachment",
                result=header + "]\n" + text,
            )
        return ToolResult(
            tool_call_id=tool_call.toolCallId,
            tool_name="read_attachment",
            result=header + " - binary, not decoded. Use copy_attachment_to_workspace to persist it into the workspace, then read_file.]",
        )
