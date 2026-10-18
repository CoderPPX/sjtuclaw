"""Typed, cancellation-aware workspace tools for the new runner."""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, StrictInt
from pydantic_ai import ApprovalRequired, RunContext, ToolFailed
from pydantic_ai.toolsets import FunctionToolset

from agent.runtime.RunDeps import PydanticRunDeps
from agent.runtime.ToolResultPolicy import limitResult
from agent.workspace.FileOperations import (Replacement, FileOperationError, readFile, prepareEdit, snapshot, fingerprint, atomicWrite)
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


def _target(ctx: RunContext[PydanticRunDeps], path: str) -> Path:
    return _resolver(ctx).resolve(path, allow_external=ctx.deps.owner.approval_mode == "full")


def _authorizeWrite(ctx: RunContext[PydanticRunDeps], name: str, arguments: dict[str, Any], target: Path, original: bytes | None) -> None:
    # Bind deferred approval to the file version actually shown to the user.
    key = ctx.tool_call_id or name + ":" + str(target)
    current = (str(target), fingerprint(original))
    previous = ctx.deps.file_write_snapshots.get(key)
    if ctx.tool_call_approved and previous is not None and previous != current:
        raise ToolFailed("File changed while awaiting approval; re-read and retry")
    ctx.deps.file_write_snapshots[key] = current
    _authorize(ctx, name, arguments, "workspace_write")


def buildAsyncWorkspaceToolset() -> FunctionToolset:
    toolset = FunctionToolset(id="workspace-async")

    @toolset.tool(metadata={'modes': ['session']})
    async def get_workspace(ctx: RunContext[PydanticRunDeps]) -> str:
        """Get the absolute path of the current Session workspace."""
        manager = ctx.deps.workspace_manager
        if manager is None:
            raise ToolFailed("No workspace bound to this Session")
        workspace = manager.getWorkspace(ctx.deps.owner_id)
        if workspace is None:
            raise ToolFailed("No workspace bound to this Session")
        return str(workspace.rootPath)

    @toolset.tool_plain(metadata={'modes': ['session']})
    def current_time() -> str:
        """Get the current local date and time in ISO 8601 format."""
        return datetime.now().astimezone().isoformat()

    @toolset.tool(metadata={'modes': ['session']})
    async def read_file(
        ctx: RunContext[PydanticRunDeps],
        path: str,
        offset: Annotated[StrictInt, Field(ge=1)] = 1,
        limit: Annotated[StrictInt, Field(ge=1)] | None = None,
    ) -> dict[str, Any]:
        """Read UTF-8 text without adding line-number prefixes.

        path is workspace-relative or a permitted absolute path. offset is a
        1-based line number; limit is the maximum line count, not an end line.
        Omit limit to read until EOF or the shared output budget. Continue with
        next_offset when eof=false. truncated=true means the budget stopped the
        read; choosing a smaller limit is not truncation. Binary/invalid UTF-8
        files fail explicitly. Use run_command for searching and directories.
        """
        try:
            return await asyncio.to_thread(readFile, _target(ctx, path), offset, limit)
        except (OSError, UnicodeError, FileOperationError, PathResolverError) as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool(sequential=True, metadata={'modes': ['session']})
    async def write_file(
        ctx: RunContext[PydanticRunDeps], path: str, content: str,
    ) -> dict[str, Any]:
        """Create or fully overwrite a UTF-8 file, creating parent directories.

        Use for new files and intentional complete rewrites. Use edit_file for
        targeted changes. Existing files are replaced in full; there is no append
        mode. path is workspace-relative or a permitted absolute path.
        """
        try:
            if "\0" in content:
                raise FileOperationError("content contains NUL; binary writes are unsupported")
            target = _target(ctx, path)
            original = await asyncio.to_thread(snapshot, target)
            operation = "create" if original is None else "overwrite"
            _authorizeWrite(ctx, "write_file", {"path": path, "resolved_path": str(target),
                "operation": operation, "content": content}, target, original)
            if _target(ctx, path) != target:
                raise FileOperationError("Target path changed; retry the operation")
            encoded = content.encode("utf-8")
            await asyncio.to_thread(atomicWrite, target, encoded, original)
            return {"path": str(target), "operation": operation, "bytes_written": len(encoded)}
        except (OSError, UnicodeError, FileOperationError, PathResolverError) as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool(sequential=True, metadata={'modes': ['session']})
    async def edit_file(
        ctx: RunContext[PydanticRunDeps], path: str,
        edits: Annotated[list[Replacement], Field(min_length=1)],
    ) -> dict[str, Any]:
        """Precisely edit an existing UTF-8 file using one or more replacements.

        Each edits[].old_text must match a unique, non-overlapping region of the
        ORIGINAL file. All replacements are validated before any write; they do
        not run sequentially against earlier results. Merge overlapping edits.
        new_text="" deletes the matched text. Preserve exact spaces and tabs;
        no fuzzy matching or replace_all. BOM and existing line endings are
        preserved. Use write_file to create files. Re-read after a conflict.
        """
        try:
            target = _target(ctx, path)
            original = await asyncio.to_thread(snapshot, target)
            encoded, diff = await asyncio.to_thread(prepareEdit, original, edits)
            _authorizeWrite(ctx, "edit_file", {"path": path, "resolved_path": str(target),
                "edits": [edit.model_dump() for edit in edits]}, target, original)
            if _target(ctx, path) != target:
                raise FileOperationError("Target path changed; retry the operation")
            await asyncio.to_thread(atomicWrite, target, encoded, original)
            return limitResult({"path": str(target), "replacements": len(edits), "diff": diff})
        except (OSError, UnicodeError, FileOperationError, PathResolverError) as error:
            raise ToolFailed(str(error)) from error

    @toolset.tool(sequential=True, metadata={'modes': ['session']})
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
