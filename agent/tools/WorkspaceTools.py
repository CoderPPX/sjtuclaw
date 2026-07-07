"""Workspace tools — all operate on the current session's bound workspace.

Every tool resolves paths through the session's PathResolver, so file access
is sandboxed to the directory chosen at session creation. There is no
set_workspace tool: a session's workspace is immutable for its lifetime.
"""

import fnmatch
import os
import re
import subprocess
import uuid
from pathlib import Path

from agent.tools.Tool import Tool
from agent.tools.ToolDefinition import ToolDefinition
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolResult import ToolResult
from agent.workspace.WorkspaceManager import WorkspaceManager
from agent.workspace.PathResolver import PathResolverError


_SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "dist",
              "build", ".mypy_cache", ".pytest_cache", ".tox", "target"}
_BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".pdf",
               ".zip", ".gz", ".tar", ".tgz", ".7z", ".rar", ".mp3", ".mp4",
               ".mov", ".avi", ".mkv", ".woff", ".woff2", ".ttf", ".otf", ".eot",
               ".class", ".so", ".dll", ".exe", ".bin", ".pyc", ".db", ".sqlite",
               ".lock", ".min.js", ".min.css"}


def _noWorkspace(tool_call: ToolCall, tool_name: str) -> ToolResult:
    return ToolResult(
        tool_call_id=tool_call.tool_call_id,
        tool_name=tool_name,
        result="No workspace bound to this session.",
        is_error=True,
    )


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
        ws = self._wm.getWorkspace(tool_call.session_id)
        if ws is None:
            return _noWorkspace(tool_call, "get_workspace")
        return ToolResult(
            tool_call_id=tool_call.tool_call_id,
            tool_name="get_workspace",
            result=str(ws.root_path),
        )


class ReadFileTool(Tool):
    """Read a text file from the session workspace."""

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._wm: WorkspaceManager = workspace_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="read_file",
            description="Read a text file from the session workspace",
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

        resolver = self._wm.getResolver(tool_call.session_id)
        if resolver is None:
            return _noWorkspace(tool_call, "read_file")
        try:
            resolved = resolver.resolve(path_str)
        except PathResolverError as e:
            return ToolResult(tool_call_id=tool_call.tool_call_id, tool_name="read_file",
                              result=str(e), is_error=True)
        if not resolved.is_file():
            return ToolResult(tool_call_id=tool_call.tool_call_id, tool_name="read_file",
                              result=f"Not a file: {path_str}", is_error=True)
        try:
            data = resolved.read_bytes()
        except OSError as e:
            return ToolResult(tool_call_id=tool_call.tool_call_id, tool_name="read_file",
                              result=f"Read failed: {e}", is_error=True)
        text = data[:max_bytes].decode("utf-8", errors="replace")
        if len(data) > max_bytes:
            text += f"\n...[truncated, {len(data) - max_bytes} more bytes]"
        return ToolResult(
            tool_call_id=tool_call.tool_call_id,
            tool_name="read_file",
            result=text,
        )


class WriteFileTool(Tool):
    """Create, overwrite, or append to a file in the session workspace."""

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._wm: WorkspaceManager = workspace_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="write_file",
            description="Create, overwrite, or append to a file in the session workspace",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path inside the workspace"},
                    "content": {"type": "string", "description": "File content to write"},
                    "mode": {"type": "string", "description": "overwrite (default) or append"},
                },
                "required": ["path", "content"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        args = tool_call.arguments
        path_str = str(args.get("path", ""))
        content = str(args.get("content", ""))
        mode = str(args.get("mode", "overwrite") or "overwrite")

        resolver = self._wm.getResolver(tool_call.session_id)
        if resolver is None:
            return _noWorkspace(tool_call, "write_file")
        try:
            resolved = resolver.resolve(path_str)
        except PathResolverError as e:
            return ToolResult(tool_call_id=tool_call.tool_call_id, tool_name="write_file",
                              result=str(e), is_error=True)
        try:
            resolved.parent.mkdir(parents=True, exist_ok=True)
            if mode == "append" and resolved.exists():
                with open(resolved, "a", encoding="utf-8") as f:
                    f.write(content)
            else:
                with open(resolved, "w", encoding="utf-8") as f:
                    f.write(content)
        except OSError as e:
            return ToolResult(tool_call_id=tool_call.tool_call_id, tool_name="write_file",
                              result=f"File write failed: {e}", is_error=True)
        return ToolResult(
            tool_call_id=tool_call.tool_call_id,
            tool_name="write_file",
            result=f"File written: {path_str} ({mode})",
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

        ws = self._wm.getWorkspace(tool_call.session_id)
        if ws is None:
            return _noWorkspace(tool_call, "search_file")
        root = ws.root_path
        if not pattern:
            return ToolResult(tool_call_id=tool_call.tool_call_id, tool_name="search_file",
                              result="Empty pattern.", is_error=True)
        if is_regex:
            try:
                rx = re.compile(pattern)
            except re.error as e:
                return ToolResult(tool_call_id=tool_call.tool_call_id, tool_name="search_file",
                                  result=f"Invalid regex: {e}", is_error=True)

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
            tool_call_id=tool_call.tool_call_id,
            tool_name="search_file",
            result=result,
        )


class ShellTool(Tool):
    """Execute shell commands within the workspace."""

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._wm: WorkspaceManager = workspace_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="run_command",
            description="Execute a shell command in the workspace directory",
            parameters={
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to execute"},
                    "timeout": {"type": "integer", "description": "Timeout in seconds"},
                },
                "required": ["command"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        args = tool_call.arguments
        command = str(args.get("command", ""))
        timeout = int(args.get("timeout", 30) or 30)

        ws = self._wm.getWorkspace(tool_call.session_id)
        if ws is None:
            return _noWorkspace(tool_call, "run_command")
        cwd = str(ws.root_path)
        resolver = self._wm.getResolver(tool_call.session_id)
        if resolver and not resolver.validate(Path(cwd)):
            return ToolResult(
                tool_call_id=tool_call.tool_call_id, tool_name="run_command",
                result="Current directory is outside workspace.", is_error=True,
            )
        try:
            result = subprocess.run(
                command, shell=True, cwd=cwd, capture_output=True,
                text=True, timeout=timeout,
            )
            output = result.stdout
            if result.stderr:
                output += "\n[stderr]\n" + result.stderr
            return ToolResult(
                tool_call_id=tool_call.tool_call_id, tool_name="run_command",
                result=f"exit_code={result.returncode}\n{output[:4000]}",
            )
        except subprocess.TimeoutExpired:
            return ToolResult(
                tool_call_id=tool_call.tool_call_id, tool_name="run_command",
                result=f"Command timed out after {timeout}s", is_error=True,
            )
        except OSError as e:
            return ToolResult(
                tool_call_id=tool_call.tool_call_id, tool_name="run_command",
                result=f"Command failed: {e}", is_error=True,
            )


class DownloadTool(Tool):
    """Register a workspace file for download."""

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._wm: WorkspaceManager = workspace_manager
        self._downloads: dict[str, Path] = {}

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

        resolver = self._wm.getResolver(tool_call.session_id)
        if resolver is None:
            return _noWorkspace(tool_call, "create_download")
        try:
            resolved = resolver.resolve(path_str)
        except PathResolverError as e:
            return ToolResult(tool_call_id=tool_call.tool_call_id, tool_name="create_download",
                              result=str(e), is_error=True)
        if not resolved.exists():
            return ToolResult(tool_call_id=tool_call.tool_call_id, tool_name="create_download",
                              result=f"File not found: {path_str}", is_error=True)
        download_id = str(uuid.uuid4())
        self._downloads[download_id] = resolved
        return ToolResult(
            tool_call_id=tool_call.tool_call_id,
            tool_name="create_download",
            result=f"Download ready: download_id={download_id}, filename={resolved.name}",
        )
