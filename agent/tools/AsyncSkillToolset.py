from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
from pathlib import Path
import sys

from pydantic_ai import ApprovalRequired, RunContext, ToolFailed
from pydantic_ai.toolsets import FunctionToolset

from agent.runtime.RunDeps import PydanticRunDeps
from agent.skills.SkillLoader import SkillLoadError


_TEXT_SUFFIXES = {
    ".bash", ".cfg", ".csv", ".html", ".ini", ".js", ".json", ".md",
    ".mjs", ".py", ".sh", ".toml", ".tsv", ".txt", ".xml", ".yaml", ".yml",
}
_SCRIPT_INTERPRETERS = {
    ".py": lambda path: [sys.executable, str(path)],
    ".sh": lambda path: ["bash", str(path)],
    ".bash": lambda path: ["bash", str(path)],
    ".js": lambda path: ["node", str(path)],
    ".mjs": lambda path: ["node", str(path)],
    ".cjs": lambda path: ["node", str(path)],
}


def buildAsyncSkillToolset() -> FunctionToolset:
    toolset = FunctionToolset(id="skills-async")

    @toolset.tool(sequential=True)
    async def select_skill(
        ctx: RunContext[PydanticRunDeps],
        skill_name: str,
        reason: str,
    ) -> str:
        """Load a skill's instructions for the current run."""
        registry = ctx.deps.skill_registry
        if registry is None:
            raise ToolFailed("Skills are not configured")
        skill = registry.get(skill_name)
        if skill is None:
            raise ToolFailed(f"Skill not found: {skill_name}")
        policy = ctx.deps.permission_policy
        if policy is not None:
            decision = policy.decide(
                "select_skill",
                {"skill_name": skill_name, "reason": reason},
                "shell",
                mode=ctx.deps.owner.approval_mode,
            )
            if decision.action == "deny":
                raise ToolFailed(decision.reason)
            if decision.action == "approval" and not ctx.tool_call_approved:
                raise ApprovalRequired(metadata={"reason": decision.reason})
        ctx.deps.owner.selected_skill = skill_name
        from datetime import datetime, timezone
        ctx.deps.owner.skill_usage.append({"skill_name": skill_name, "source": "auto", "reason": reason,
            "created_at": datetime.now(timezone.utc).isoformat()})
        return skill.toContextBlock()

    @toolset.tool
    async def read_skill_resource(
        ctx: RunContext[PydanticRunDeps],
        skill_name: str,
        resource_path: str,
    ) -> str:
        """Read a selected Skill reference or return metadata for binary assets."""
        registry = ctx.deps.skill_registry
        if registry is None:
            raise ToolFailed("Skills are not configured")
        if not skill_name.strip() or not resource_path.strip():
            raise ToolFailed("skill_name and resource_path are required")
        try:
            path = await asyncio.to_thread(
                registry.resolveResource, skill_name.strip(), resource_path.strip()
            )
            content = await asyncio.to_thread(path.read_bytes)
        except (SkillLoadError, OSError) as error:
            raise ToolFailed(str(error)) from error
        mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        metadata = {
            "skill_name": skill_name,
            "resource_path": resource_path,
            "mime_type": mime_type,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
        if path.suffix.lower() in _TEXT_SUFFIXES or mime_type.startswith("text/"):
            try:
                text = content.decode("utf-8")
            except UnicodeDecodeError:
                metadata["binary"] = True
                return json.dumps(metadata, ensure_ascii=False, indent=2)
            metadata["binary"] = False
            return json.dumps(metadata, ensure_ascii=False) + "\n\n" + text
        metadata["binary"] = True
        return json.dumps(metadata, ensure_ascii=False, indent=2)

    @toolset.tool(sequential=True)
    async def run_skill_script(
        ctx: RunContext[PydanticRunDeps],
        skill_name: str,
        script_path: str,
        args: list[str],
    ) -> str:
        """Run a bundled Python, shell, or JavaScript Skill script."""
        registry = ctx.deps.skill_registry
        if registry is None:
            raise ToolFailed("Skills are not configured")
        if not skill_name.strip() or not script_path.strip():
            raise ToolFailed("skill_name and script_path are required")
        if any(not isinstance(value, str) for value in args):
            raise ToolFailed("args must be an array of strings")
        try:
            script = await asyncio.to_thread(
                registry.resolveResource, skill_name.strip(), script_path.strip(), "scripts"
            )
            script = script.resolve()
            skill_dir = (await asyncio.to_thread(registry.skillDirectory, skill_name.strip())).resolve()
            script.relative_to(skill_dir)
        except (SkillLoadError, OSError, ValueError) as error:
            raise ToolFailed(str(error)) from error
        factory = _SCRIPT_INTERPRETERS.get(script.suffix.lower())
        if factory is None:
            raise ToolFailed(f"Unsupported script type: {script.suffix or '(no extension)'}")
        policy = ctx.deps.permission_policy
        if policy is not None:
            arguments = {"skill_name": skill_name, "script_path": script_path, "args": args}
            decision = policy.decide("run_skill_script", arguments, "shell", mode=ctx.deps.owner.approval_mode)
            if decision.action == "deny":
                raise ToolFailed(decision.reason)
            if decision.action == "approval" and not ctx.tool_call_approved:
                raise ApprovalRequired(metadata={"reason": decision.reason})
        process = await asyncio.create_subprocess_exec(
            *factory(script), *args,
            cwd=skill_dir,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=120)
        except asyncio.CancelledError:
            if process.returncode is None:
                process.terminate()
                await process.wait()
            raise
        except asyncio.TimeoutError as error:
            if process.returncode is None:
                process.terminate()
                await process.wait()
            raise ToolFailed("Skill script timed out after 120 seconds") from error
        return json.dumps({
            "skill_name": skill_name,
            "script_path": script_path,
            "stdout": stdout.decode("utf-8", errors="replace"),
            "stderr": stderr.decode("utf-8", errors="replace"),
            "exit_code": process.returncode,
        }, ensure_ascii=False)

    return toolset
