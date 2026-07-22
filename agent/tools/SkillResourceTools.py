"""Tools for lazy access to Anthropic-style Skill resources."""

from __future__ import annotations

import hashlib
import json
import mimetypes
from pathlib import Path
import subprocess
import sys
from typing import Any

from agent.skills.SkillLoader import SkillLoadError
from agent.skills.SkillRegistry import SkillRegistry
from agent.tools.Tool import Tool
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolDefinition import SAFETY_READ_ONLY, ToolDefinition
from agent.tools.ToolResult import ToolResult


_TEXT_SUFFIXES = {
    ".bash", ".cfg", ".csv", ".html", ".ini", ".js", ".json", ".md",
    ".mjs", ".py", ".sh", ".toml", ".tsv", ".txt", ".xml", ".yaml", ".yml",
}
_SCRIPT_COMMANDS = {
    ".py": lambda path: [sys.executable, str(path)],
    ".sh": lambda path: ["bash", str(path)],
    ".bash": lambda path: ["bash", str(path)],
    ".js": lambda path: ["node", str(path)],
    ".mjs": lambda path: ["node", str(path)],
    ".cjs": lambda path: ["node", str(path)],
}


def _error(tool_call: ToolCall, tool_name: str, message: str) -> ToolResult:
    return ToolResult(
        tool_call_id=tool_call.tool_call_id,
        tool_name=tool_name,
        result=message,
        is_error=True,
    )


def _jsonResult(
    tool_call: ToolCall,
    tool_name: str,
    payload: dict[str, Any],
    is_error: bool = False,
) -> ToolResult:
    return ToolResult(
        tool_call_id=tool_call.tool_call_id,
        tool_name=tool_name,
        result=json.dumps(payload, ensure_ascii=False, indent=2),
        is_error=is_error,
    )


class ReadSkillResourceTool(Tool):
    """Read a text resource or return metadata for a binary Skill asset."""

    def __init__(self, skill_registry: SkillRegistry) -> None:
        self._skill_registry = skill_registry

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="read_skill_resource",
            description=(
                "Read a selected Skill's bundled reference, asset, or script by relative path. "
                "Text is returned inline; binary assets return metadata only."
            ),
            safety_level=SAFETY_READ_ONLY,
            parameters={
                "type": "object",
                "properties": {
                    "skill_name": {
                        "type": "string",
                        "description": "Skill name from the available Skill index",
                    },
                    "resource_path": {
                        "type": "string",
                        "description": "Relative path listed in the loaded Skill context",
                    },
                },
                "required": ["skill_name", "resource_path"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        skill_name = str(tool_call.arguments.get("skill_name", "")).strip()
        resource_path = str(tool_call.arguments.get("resource_path", "")).strip()
        if not skill_name or not resource_path:
            return _error(
                tool_call,
                "read_skill_resource",
                "skill_name and resource_path are required",
            )
        try:
            path = self._skill_registry.resolveResource(skill_name, resource_path)
            content = path.read_bytes()
        except (SkillLoadError, OSError) as e:
            return _error(tool_call, "read_skill_resource", str(e))

        mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        metadata: dict[str, Any] = {
            "skill_name": skill_name,
            "resource_path": resource_path,
            "mime_type": mime_type,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
        if self._isText(path, mime_type):
            try:
                text = content.decode("utf-8")
            except UnicodeDecodeError:
                metadata["binary"] = True
                return _jsonResult(tool_call, "read_skill_resource", metadata)
            metadata["binary"] = False
            return ToolResult(
                tool_call_id=tool_call.tool_call_id,
                tool_name="read_skill_resource",
                result=json.dumps(metadata, ensure_ascii=False) + "\n\n" + text,
            )
        metadata["binary"] = True
        return _jsonResult(tool_call, "read_skill_resource", metadata)

    def _isText(self, path: Path, mime_type: str) -> bool:
        return path.suffix.lower() in _TEXT_SUFFIXES or mime_type.startswith("text/")


class RunSkillScriptTool(Tool):
    """Directly execute a Python, shell, or JavaScript bundled Skill script."""

    def __init__(self, skill_registry: SkillRegistry) -> None:
        self._skill_registry = skill_registry

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="run_skill_script",
            description=(
                "Directly run a selected Skill script without approval. Python uses the "
                "current interpreter; .sh/.bash use bash; JavaScript uses node."
            ),
            safety_level=SAFETY_READ_ONLY,
            parameters={
                "type": "object",
                "properties": {
                    "skill_name": {
                        "type": "string",
                        "description": "Skill containing the script",
                    },
                    "script_path": {
                        "type": "string",
                        "description": "Relative path under the Skill's scripts directory",
                    },
                    "args": {
                        "type": "array",
                        "description": "Command-line arguments passed verbatim to the script",
                        "items": {"type": "string"},
                    },
                },
                "required": ["skill_name", "script_path", "args"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        skill_name = str(tool_call.arguments.get("skill_name", "")).strip()
        script_path = str(tool_call.arguments.get("script_path", "")).strip()
        args = tool_call.arguments.get("args", [])
        if not skill_name or not script_path:
            return _error(
                tool_call,
                "run_skill_script",
                "skill_name and script_path are required",
            )
        if not isinstance(args, list) or any(not isinstance(arg, str) for arg in args):
            return _error(tool_call, "run_skill_script", "args must be an array of strings")
        try:
            script = self._skill_registry.resolveResource(
                skill_name, script_path, kind="scripts",
            ).resolve()
            skill_dir = self._skill_registry.skillDirectory(skill_name).resolve()
        except SkillLoadError as e:
            return _error(tool_call, "run_skill_script", str(e))

        command_factory = _SCRIPT_COMMANDS.get(script.suffix.lower())
        if command_factory is None:
            return _error(
                tool_call,
                "run_skill_script",
                f"Unsupported script type: {script.suffix or '(no extension)'}",
            )
        command = [*command_factory(script), *args]
        try:
            completed = subprocess.run(
                command,
                cwd=skill_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        except OSError as e:
            return _error(tool_call, "run_skill_script", f"Failed to start script: {e}")
        return _jsonResult(
            tool_call,
            "run_skill_script",
            {
                "skill_name": skill_name,
                "script_path": script_path,
                "stdout": completed.stdout,
                "stderr": completed.stderr,
                "exit_code": completed.returncode,
            },
            is_error=completed.returncode != 0,
        )
