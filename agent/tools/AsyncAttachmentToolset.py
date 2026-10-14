"""Typed attachment and workspace-download tools for PydanticAI."""

from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
from pathlib import Path
from typing import Any

from pydantic_ai import ApprovalRequired, RunContext, ToolFailed
from pydantic_ai.toolsets import FunctionToolset

from agent.documents.DocumentParser import DocumentParseError
from agent.runtime.RunDeps import PydanticRunDeps
from agent.workspace.PathResolver import PathResolverError


_TEXT_MIME_PREFIXES = ("text/", "application/json", "application/xml",
                       "application/javascript", "application/x-yaml",
                       "application/x-sh")
_DOCUMENT_EXTENSIONS = {".pdf", ".docx", ".xlsx"}


def _is_document(filename: str, mime_type: str) -> bool:
    if Path(filename).suffix.lower() in _DOCUMENT_EXTENSIONS:
        return True
    return (
        mime_type == "application/pdf"
        or mime_type.endswith("wordprocessingml.document")
        or mime_type.endswith("spreadsheetml.sheet")
    )


def _is_text(mime_type: str) -> bool:
    return (
        any(mime_type.startswith(prefix) for prefix in _TEXT_MIME_PREFIXES)
        or mime_type.endswith("+xml")
        or mime_type.endswith("+json")
    )


def _authorize(ctx: RunContext[PydanticRunDeps], name: str, args: dict[str, Any]) -> None:
    policy = ctx.deps.permission_policy
    if policy is None:
        return
    decision = policy.decide(
        name,
        args,
        "workspace_write",
        mode=ctx.deps.owner.approval_mode,
    )
    if decision.action == "deny":
        raise ToolFailed(decision.reason)
    if decision.action == "approval" and not ctx.tool_call_approved:
        raise ApprovalRequired(metadata={"reason": decision.reason})


def _format_document(parsed: Any, max_chars: int) -> str:
    text = parsed.text
    if len(text) > max_chars:
        text = text[:max_chars] + f"\n...[truncated, {len(text) - max_chars} more chars]"
    return text


def buildAsyncAttachmentToolset(*, include_workspace_writes: bool) -> FunctionToolset:
    toolset = FunctionToolset(id="attachments-async")

    @toolset.tool
    async def read_attachment(
        ctx: RunContext[PydanticRunDeps],
        attachment_id: str,
        max_bytes: int = 200_000,
    ) -> str:
        """Read an uploaded attachment, parsing supported documents when possible."""
        service = ctx.deps.attachment_service
        if service is None:
            raise ToolFailed("Attachments are not configured")
        attachment_id = str(attachment_id).strip()
        if not attachment_id:
            raise ToolFailed("attachment_id is required")
        attachment = await asyncio.to_thread(
            service.get, ctx.deps.owner_id, attachment_id
        )
        if attachment is None:
            raise ToolFailed(f"Attachment not found: {attachment_id}")
        content = await asyncio.to_thread(
            service.loadContent, ctx.deps.owner_id, attachment_id
        )
        if content is None:
            raise ToolFailed(f"Attachment content missing: {attachment_id}")
        max_bytes = max(1, min(int(max_bytes), 1_000_000))
        header = f"[{attachment.filename} ({attachment.mime_type}, {attachment.size} bytes)"
        parser = ctx.deps.document_parser
        if parser is not None and _is_document(attachment.filename, attachment.mime_type):
            try:
                parsed = await asyncio.to_thread(
                    parser.parseAttachment,
                    content,
                    attachment.mime_type,
                    attachment.filename,
                )
            except DocumentParseError as error:
                raise ToolFailed(header + f" - parse failed: {error}]") from error
            note = f" - parsed ({parsed.parser}, {parsed.page_count} pages)"
            if parsed.warnings:
                note += "; warnings: " + "; ".join(parsed.warnings)
            return header + note + "]\n" + _format_document(parsed, max_bytes)
        if _is_text(attachment.mime_type):
            text = content[:max_bytes].decode("utf-8", errors="replace")
            if len(content) > max_bytes:
                text += f"\n...[truncated, {len(content) - max_bytes} more bytes]"
            return header + "]\n" + text
        if attachment.mime_type.startswith("image/"):
            # Images are delivered as BinaryContent via prompt injection, so
            # pointing at the workspace tools would dead-end in Chat (they are
            # Session-only) and never yield pixels anywhere.
            return header + (
                " - binary image, not decoded as text. Vision-capable models "
                "see the image directly once it is injected into the "
                "conversation (newly extracted images arrive on the next "
                "turn); no further read is needed.]"
            )
        return header + (
            " - binary, not decoded. Use copy_attachment_to_workspace to persist "
            "it into the workspace, then read_file.]"
        )

    if include_workspace_writes:
        @toolset.tool(sequential=True)
        async def copy_attachment_to_workspace(
            ctx: RunContext[PydanticRunDeps],
            attachment_id: str,
            target_path: str,
        ) -> str:
            """Copy an uploaded attachment into the current Session workspace."""
            _authorize(ctx, "copy_attachment_to_workspace", {"target_path": target_path})
            manager = ctx.deps.workspace_manager
            service = ctx.deps.attachment_service
            if manager is None or service is None:
                raise ToolFailed("Workspace or attachments are not configured")
            resolver = manager.getResolver(ctx.deps.owner_id)
            if resolver is None:
                raise ToolFailed("No workspace bound to this Session")
            content = await asyncio.to_thread(
                service.loadContent, ctx.deps.owner_id, attachment_id
            )
            if content is None:
                raise ToolFailed(f"Attachment not found: {attachment_id}")
            try:
                target = resolver.resolve(target_path)
            except PathResolverError as error:
                raise ToolFailed(str(error)) from error
            await asyncio.to_thread(target.parent.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(target.write_bytes, content)
            return f"Copied: source_attachment={attachment_id}, target_path={target_path}"

        @toolset.tool(sequential=True)
        async def create_download(
            ctx: RunContext[PydanticRunDeps],
            path: str,
        ) -> str:
            """Register a workspace file for download through the Gateway."""
            manager = ctx.deps.workspace_manager
            registry = ctx.deps.download_registry
            if manager is None or registry is None:
                raise ToolFailed("Workspace or downloads are not configured")
            resolver = manager.getResolver(ctx.deps.owner_id)
            if resolver is None:
                raise ToolFailed("No workspace bound to this Session")
            try:
                target = resolver.resolve(path)
            except PathResolverError as error:
                raise ToolFailed(str(error)) from error
            if not target.exists():
                raise ToolFailed(f"File not found: {path}")
            download_id = await asyncio.to_thread(registry.register, target)
            return f"Download ready: download_id={download_id}, filename={target.name}"

    return toolset
