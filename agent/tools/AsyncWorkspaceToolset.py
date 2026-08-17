"""Typed, cancellation-aware workspace tools for the new runner."""

from __future__ import annotations

import asyncio
from datetime import datetime
import os
from pathlib import Path
import re
import tempfile
from typing import Any

from pydantic_ai import ApprovalRequired, RunContext, ToolFailed
from pydantic_ai.toolsets import FunctionToolset

from agent.runtime.RunDeps import PydanticRunDeps
from agent.workspace.PathResolver import PathResolver, PathResolverError


_OUTPUT_CAP = 10_000


def _resolver(ctx: RunContext[PydanticRunDeps]) -> PathResolver:
    manager = ctx.deps.workspace_manager
    if manager is None:
        raise ToolFailed("No workspace bound to this Session")
    resolver = manager.getResolver(ctx.deps.owner_id)
    if resolver is None:
        raise ToolFailed("No workspace bound to this Session")
    return resolver


def _authorize(
    ctx: RunContext[PydanticRunDeps],
    name: str,
    arguments: dict[str, Any],
    safety: str,
) -> None:
    policy = ctx.deps.permission_policy
    if policy is None:
        return
    decision = policy.decide(
        name,
        arguments,
        safety,
        mode=getattr(ctx.deps.owner, "approvalMode", None),
    )
    if decision.action == "deny":
        raise ToolFailed(decision.reason)
    if decision.action == "approval" and not ctx.tool_call_approved:
        raise ApprovalRequired(metadata={"reason": decision.reason})


def _atomicWrite(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def buildAsyncWorkspaceToolset() -> FunctionToolset:
    toolset = FunctionToolset(id="workspace-async")

    @toolset.tool
    async def get_workspace(ctx: RunContext[PydanticRunDeps]) -> str:
        """Get the absolute path of the current Session workspace."""
        manager = ctx.deps.workspace_manager
        if manager is None:
            raise ToolFailed("No workspace bound to this Session")
        workspace = manager.getWorkspace(ctx.deps.owner_id)
        if workspace is None:
            raise ToolFailed("No workspace bound to this Session")
        return str(workspace.rootPath)

    @toolset.tool_plain
    def current_time() -> str:
        """Get the current local date and time in ISO 8601 format."""
        return datetime.now().astimezone().isoformat()

    @toolset.tool
    async def list_dir(
        ctx: RunContext[PydanticRunDeps],
        path: str = "",
    ) -> str:
        """List files and directories under a relative workspace path."""
        resolver = _resolver(ctx)
        try:
            target = resolver.resolve(path) if path else resolver.resolve(".")
        except PathResolverError as error:
            raise ToolFailed(str(error)) from error
        if not target.is_dir():
            raise ToolFailed(f"Not a directory: {path}")
        entries = await asyncio.to_thread(
            lambda: sorted(target.iterdir(), key=lambda value: (not value.is_dir(), value.name.lower()))
        )
        return "\n".join(
            f"{entry.name}\t[{'dir' if entry.is_dir() else 'file'}]"
            for entry in entries
        ) or "(empty)"

    @toolset.tool
    async def read_file(
        ctx: RunContext[PydanticRunDeps],
        path: str,
        max_bytes: int = 200_000,
    ) -> str:
        """Read a UTF-8 text file inside the Session workspace."""
        resolver = _resolver(ctx)
        try:
            target = resolver.resolve(path)
        except PathResolverError as error:
            raise ToolFailed(str(error)) from error
        if not target.is_file():
            raise ToolFailed(f"Not a file: {path}")
        data = await asyncio.to_thread(target.read_bytes)
        limit = max(1, min(int(max_bytes), 1_000_000))
        text = data[:limit].decode("utf-8", errors="replace")
        if len(data) > limit:
            text += f"\n...[truncated, {len(data) - limit} more bytes]"
        return text

    @toolset.tool
    async def search_file(
        ctx: RunContext[PydanticRunDeps],
        pattern: str,
        path: str = "",
        regex: bool = False,
        max_results: int = 100,
    ) -> str:
        """Search text files below a workspace path."""
        resolver = _resolver(ctx)
        try:
            root = resolver.resolve(path) if path else resolver.resolve(".")
        except PathResolverError as error:
            raise ToolFailed(str(error)) from error
        expression = re.compile(pattern) if regex else None
        cap = max(1, min(int(max_results), 500))

        def search() -> list[str]:
            results: list[str] = []
            candidates = [root] if root.is_file() else root.rglob("*")
            for candidate in candidates:
                if len(results) >= cap or not candidate.is_file():
                    continue
                if any(part in {".git", "node_modules", "__pycache__", ".venv"} for part in candidate.parts):
                    continue
                try:
                    text = candidate.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                for line_no, line in enumerate(text.splitlines(), 1):
                    matched = bool(expression.search(line)) if expression else pattern in line
                    if matched:
                        results.append(f"{candidate.relative_to(root.parent)}:{line_no}:{line}")
                        if len(results) >= cap:
                            break
            return results

        return "\n".join(await asyncio.to_thread(search)) or "No matches."

    @toolset.tool(sequential=True)
    async def create_file(
        ctx: RunContext[PydanticRunDeps],
        path: str,
        content: str,
    ) -> str:
        """Create a new workspace file atomically."""
        _authorize(ctx, "create_file", {"path": path}, "workspace_write")
        resolver = _resolver(ctx)
        try:
            target = resolver.resolve(path)
        except PathResolverError as error:
            raise ToolFailed(str(error)) from error
        if target.exists():
            raise ToolFailed(f"File already exists: {path}")
        await asyncio.to_thread(_atomicWrite, target, content)
        return f"Created: {path}"

    @toolset.tool(sequential=True)
    async def overwrite_file(
        ctx: RunContext[PydanticRunDeps],
        path: str,
        content: str,
    ) -> str:
        """Atomically replace or create a workspace file."""
        _authorize(ctx, "overwrite_file", {"path": path}, "workspace_write")
        resolver = _resolver(ctx)
        try:
            target = resolver.resolve(path)
        except PathResolverError as error:
            raise ToolFailed(str(error)) from error
        await asyncio.to_thread(_atomicWrite, target, content)
        return f"Overwritten: {path}"

    @toolset.tool(sequential=True)
    async def edit_file(
        ctx: RunContext[PydanticRunDeps],
        path: str,
        old_string: str,
        new_string: str,
        replace_all: bool = False,
    ) -> str:
        """Edit a workspace file with unique-match protection."""
        _authorize(ctx, "edit_file", {"path": path}, "workspace_write")
        resolver = _resolver(ctx)
        try:
            target = resolver.resolve(path)
        except PathResolverError as error:
            raise ToolFailed(str(error)) from error
        text = await asyncio.to_thread(target.read_text, encoding="utf-8")
        count = text.count(old_string)
        if not old_string:
            raise ToolFailed("old_string must not be empty")
        if count == 0:
            raise ToolFailed("old_string was not found")
        if count > 1 and not replace_all:
            raise ToolFailed(f"old_string matched {count} times")
        updated = text.replace(old_string, new_string) if replace_all else text.replace(old_string, new_string, 1)
        if updated == text:
            raise ToolFailed("edit produced no change")
        await asyncio.to_thread(_atomicWrite, target, updated)
        return f"Edited: {path}"

    @toolset.tool(sequential=True)
    async def new_shell(ctx: RunContext[PydanticRunDeps]) -> str:
        """Start a fresh reusable shell in the Session workspace."""
        manager = ctx.deps.workspace_manager
        shell = ctx.deps.shell_manager
        if manager is None or shell is None:
            raise ToolFailed("No workspace or shell manager is configured")
        _authorize(ctx, "new_shell", {}, "shell")
        workspace = manager.getWorkspace(ctx.deps.owner_id)
        if workspace is None:
            raise ToolFailed("No workspace bound to this Session")
        state = await asyncio.to_thread(shell.start, ctx.deps.owner_id, Path(workspace.rootPath))
        return f"Shell started. cwd={state.cwd}"

    @toolset.tool(sequential=True)
    async def run_command(
        ctx: RunContext[PydanticRunDeps],
        command: str,
        timeout: int = 30,
    ) -> str:
        """Run a command in the Session reusable shell."""
        manager = ctx.deps.workspace_manager
        shell = ctx.deps.shell_manager
        if manager is None or shell is None:
            raise ToolFailed("No workspace or shell manager is configured")
        _authorize(ctx, "run_command", {"command": command}, "shell")
        resolver = _resolver(ctx)
        state = shell.get(ctx.deps.owner_id)
        if state is None:
            raise ToolFailed("No active shell. Call new_shell first.")
        if not resolver.validate(state.cwd):
            shell.close(ctx.deps.owner_id)
            raise ToolFailed(f"cwd is outside workspace: {state.cwd}")
        stdout, stderr, code, new_cwd, timed_out = await shell.runCommandAsync(
            state, command, max(1, min(int(timeout), 3600))
        )
        if not resolver.validate(new_cwd):
            shell.close(ctx.deps.owner_id)
            raise ToolFailed(f"cwd escaped workspace: {new_cwd}")
        shell.updateCwd(ctx.deps.owner_id, new_cwd)
        parts = [
            f"exit_code={code}",
            f"cwd={new_cwd}",
            "[stdout]",
            stdout[:_OUTPUT_CAP],
        ]
        if stderr:
            parts.extend(["[stderr]", stderr[:_OUTPUT_CAP]])
        if timed_out:
            parts.append(f"[timed out after {timeout}s]")
        return "\n".join(parts)

    return toolset
