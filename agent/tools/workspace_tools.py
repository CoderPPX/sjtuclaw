"""Workspace and advanced tools for Step 8."""

import subprocess
import uuid
from pathlib import Path

from agent.tools.tool import Tool
from agent.tools.tool_definition import ToolDefinition
from agent.tools.tool_call import ToolCall
from agent.tools.tool_result import ToolResult
from agent.workspace.workspace_manager import WorkspaceManager
from agent.workspace.path_resolver import PathResolverError


class SetWorkspaceTool(Tool):
    """Create a workspace for the current session."""

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._wm: WorkspaceManager = workspace_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="set_workspace",
            description="Create a sandboxed workspace directory for file operations",
            parameters={"type": "object", "properties": {}},
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        ws = self._wm.setWorkspace(tool_call.session_id)
        return ToolResult(
            tool_call_id=tool_call.tool_call_id,
            tool_name="set_workspace",
            result=f"Workspace created at {ws.root_path}",
        )


class GetWorkspaceTool(Tool):
    """Get the current workspace path."""

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._wm: WorkspaceManager = workspace_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="get_workspace",
            description="Get the current workspace directory path",
            parameters={"type": "object", "properties": {}},
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        ws = self._wm.getWorkspace(tool_call.session_id)
        if ws is None:
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name="get_workspace",
                result="No workspace set. Use set_workspace first.",
                is_error=True,
            )
        return ToolResult(
            tool_call_id=tool_call.tool_call_id,
            tool_name="get_workspace",
            result=str(ws.root_path),
        )


class UpdateFileTool(Tool):
    """Create, overwrite, or edit files in the workspace."""

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._wm: WorkspaceManager = workspace_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="update_file",
            description="Create, overwrite, or edit a file in the workspace",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path inside workspace"},
                    "content": {"type": "string", "description": "File content to write"},
                    "operation": {"type": "string", "description": "create, overwrite, or append"},
                },
                "required": ["path", "content"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        args = tool_call.arguments
        path_str = args.get("path", "")
        content = args.get("content", "")
        operation = args.get("operation", "create")

        resolver = self._wm.getResolver(tool_call.session_id)
        if resolver is None:
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name="update_file",
                result="No workspace set. Use set_workspace first.",
                is_error=True,
            )

        try:
            resolved = resolver.resolve(path_str)
        except PathResolverError as e:
            return ToolResult(tool_call_id=tool_call.tool_call_id, tool_name="update_file",
                              result=str(e), is_error=True)

        try:
            resolved.parent.mkdir(parents=True, exist_ok=True)
            if operation == "append" and resolved.exists():
                with open(resolved, "a") as f:
                    f.write(content)
            else:
                with open(resolved, "w") as f:
                    f.write(content)
        except OSError as e:
            return ToolResult(tool_call_id=tool_call.tool_call_id, tool_name="update_file",
                              result=f"File write failed: {e}", is_error=True)

        return ToolResult(
            tool_call_id=tool_call.tool_call_id,
            tool_name="update_file",
            result=f"File written successfully: {path_str}",
        )


class ShellTool(Tool):
    """Execute shell commands within the workspace."""

    def __init__(self, workspace_manager: WorkspaceManager) -> None:
        self._wm: WorkspaceManager = workspace_manager
        self._shells: dict[str, subprocess.Popen] = {}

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
        command = args.get("command", "")
        timeout = args.get("timeout", 30)

        ws = self._wm.getWorkspace(tool_call.session_id)
        if ws is None:
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name="run_command",
                result="No workspace set. Use set_workspace first.",
                is_error=True,
            )

        cwd = str(ws.root_path)
        # Validate cwd is within workspace
        resolver = self._wm.getResolver(tool_call.session_id)
        if resolver and not resolver.validate(Path(cwd)):
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name="run_command",
                result="Current directory is outside workspace.",
                is_error=True,
            )

        try:
            result = subprocess.run(
                command,
                shell=True,
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            output = result.stdout
            if result.stderr:
                output += "\n[stderr]\n" + result.stderr
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name="run_command",
                result=f"exit_code={result.returncode}\n{output[:4000]}",
            )
        except subprocess.TimeoutExpired:
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name="run_command",
                result=f"Command timed out after {timeout}s",
                is_error=True,
            )
        except OSError as e:
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name="run_command",
                result=f"Command failed: {e}",
                is_error=True,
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
        path_str = args.get("path", "")

        resolver = self._wm.getResolver(tool_call.session_id)
        if resolver is None:
            return ToolResult(tool_call_id=tool_call.tool_call_id, tool_name="create_download",
                              result="No workspace set.", is_error=True)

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
