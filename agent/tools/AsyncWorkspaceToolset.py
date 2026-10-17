"""Typed, cancellation-aware workspace tools for the new runner."""

from __future__ import annotations

import asyncio
from datetime import datetime
import os
from pathlib import Path
import re
import tempfile
from typing import Any

from pydantic import StrictInt
from pydantic_ai import ApprovalRequired, RunContext, ToolFailed
from pydantic_ai.toolsets import FunctionToolset

from agent.runtime.RunDeps import PydanticRunDeps
from agent.runtime.ToolResultPolicy import limitResult
from agent.workspace.PathResolver import PathResolver, PathResolverError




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
        mode=ctx.deps.owner.approval_mode,
    )
    if decision.action == "deny":
        raise ToolFailed(decision.reason)
    if decision.action == "approval" and not ctx.tool_call_approved:
        raise ApprovalRequired(metadata={"reason": decision.reason, "arguments": arguments})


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
        """List files and directories under a workspace-relative or permitted absolute path."""
        resolver = _resolver(ctx)
        try:
            target = resolver.resolve(path, allow_external=ctx.deps.owner.approval_mode == "full") if path else resolver.resolve(".", allow_external=ctx.deps.owner.approval_mode == "full")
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
        """Read a UTF-8 text file at a workspace-relative or permitted absolute path."""
        resolver = _resolver(ctx)
        try:
            target = resolver.resolve(path, allow_external=ctx.deps.owner.approval_mode == "full")
        except PathResolverError as error:
            raise ToolFailed(str(error)) from error
        if not target.is_file():
            raise ToolFailed(f"Not a file: {path}")
        limit = max(1, min(int(max_bytes), 1_000_000))
        def read() -> bytes:
            with target.open("rb") as handle:
                return handle.read(limit + 1)
        data = await asyncio.to_thread(read)
        limit = max(1, min(int(max_bytes), 1_000_000))
        text = data[:limit].decode("utf-8", errors="replace")
        return limitResult(text, truncated=len(data) > limit)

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
            root = resolver.resolve(path, allow_external=ctx.deps.owner.approval_mode == "full") if path else resolver.resolve(".", allow_external=ctx.deps.owner.approval_mode == "full")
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
                if ctx.deps.owner.approval_mode != "full" and not resolver.validate(candidate):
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
            target = resolver.resolve(path, allow_external=ctx.deps.owner.approval_mode == "full")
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
            target = resolver.resolve(path, allow_external=ctx.deps.owner.approval_mode == "full")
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
            target = resolver.resolve(path, allow_external=ctx.deps.owner.approval_mode == "full")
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
    async def run_command(
        ctx: RunContext[PydanticRunDeps],
        command: str,
        workdir: str = ".",
        timeout: StrictInt | None = None,
    ) -> dict[str, Any]:
        """Execute a foreground, noninteractive command in the current host Shell.

        Each call starts independently: cd/export/venv activation do not persist.
        workdir is relative to the fixed Session workspace or an absolute path;
        external paths require Full permission. No OS sandbox is enabled.
        timeout is 1..3600 seconds; omitted uses the run's configured default.
        Output preserves a bounded prefix; truncated=true means the tail was omitted.
        """
        if not command.strip() or "\0" in command:
            raise ToolFailed("command must not be empty or contain NUL")
        if timeout is not None and (type(timeout) is not int or not 1 <= timeout <= 3600):
            raise ToolFailed("timeout must be an integer from 1 to 3600")
        executor, options = ctx.deps.command_executor, ctx.deps.command_options
        if executor is None or options is None:
            raise ToolFailed("Command execution is not configured")
        try:
            target = _resolver(ctx).resolve(workdir, allow_external=ctx.deps.owner.approval_mode == "full")
            if not target.is_dir():
                raise ToolFailed(f"Not a directory: {workdir}")
            _authorize(ctx, "run_command", {"command": command, "workdir": str(target),
                "timeout": timeout or options.default_timeout, "shell": options.shell.executable}, "shell")
            target = _resolver(ctx).resolve(workdir, allow_external=ctx.deps.owner.approval_mode == "full")
            return await executor.executeShell(command, target, options, timeout)
        except (OSError, PathResolverError) as error:
            raise ToolFailed(str(error)) from error

    return toolset
