"""Typed asynchronous Canvas LMS tools."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from pydantic_ai import ApprovalRequired, RunContext, ToolFailed
from pydantic_ai.toolsets import FunctionToolset

from agent.integrations.canvas.CanvasClient import CanvasError
from agent.integrations.canvas.CanvasLinks import (
    classifyCanvasLinksWithLLM,
    extractCanvasLinkCandidates,
)
from agent.runtime.RunDeps import PydanticRunDeps, approvalMode
from agent.workspace.PathResolver import PathResolverError


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _client(ctx: RunContext[PydanticRunDeps]) -> Any:
    if ctx.deps.canvas_client is None:
        raise ToolFailed("Canvas integration is not configured")
    return ctx.deps.canvas_client


def _authorize(
    ctx: RunContext[PydanticRunDeps],
    name: str,
    arguments: dict[str, Any],
    safety: str,
    require_confirm: bool = False,
) -> None:
    policy = ctx.deps.permission_policy
    if policy is None:
        return
    decision = policy.decide(
        name,
        arguments,
        safety,
        mode=approvalMode(ctx.deps),
        require_confirm=require_confirm,
    )
    if decision.action == "deny":
        raise ToolFailed(decision.reason)
    if decision.action == "approval" and not ctx.tool_call_approved:
        raise ApprovalRequired(metadata={"reason": decision.reason, "risk_hint": decision.risk_hint})


def _workspace_path(ctx: RunContext[PydanticRunDeps], path: str):
    manager = ctx.deps.workspace_manager
    if manager is None:
        raise ToolFailed("No workspace bound to this Session")
    resolver = manager.getResolver(ctx.deps.owner_id)
    if resolver is None:
        raise ToolFailed("No workspace resolver for this Session")
    try:
        return resolver.resolve(path)
    except PathResolverError as error:
        raise ToolFailed(str(error)) from error


def buildAsyncCanvasToolset() -> FunctionToolset:
    toolset = FunctionToolset(id="canvas-async")

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def canvas_list_courses(ctx: RunContext[PydanticRunDeps]) -> str:
        """List the user's active Canvas courses."""
        try:
            return _json(await asyncio.to_thread(_client(ctx).listCourses))
        except CanvasError as error:
            raise ToolFailed(error.message) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def canvas_list_assignments(ctx: RunContext[PydanticRunDeps], course_id: int) -> str:
        """List assignments for a Canvas course."""
        try:
            return _json(await asyncio.to_thread(_client(ctx).listAssignments, int(course_id)))
        except (CanvasError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def canvas_get_assignment_detail(
        ctx: RunContext[PydanticRunDeps], course_id: int, assignment_id: int
    ) -> str:
        """Get detailed Canvas assignment metadata."""
        try:
            return _json(await asyncio.to_thread(
                _client(ctx).getAssignmentDetail, int(course_id), int(assignment_id)
            ))
        except (CanvasError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def canvas_extract_assignment_links(
        ctx: RunContext[PydanticRunDeps],
        course_id: int,
        assignment_id: int,
        query: str = "",
        use_llm: bool = True,
    ) -> str:
        """Extract and classify links from a Canvas assignment description."""
        try:
            client = _client(ctx)
            assignment = await asyncio.to_thread(
                client.getAssignmentDetail, int(course_id), int(assignment_id)
            )
            candidates = extractCanvasLinkCandidates(
                str(assignment.get("description_html") or ""), int(course_id)
            )
        except (CanvasError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error
        classifications: dict[str, dict[str, Any]] = {}
        llm_error: str | None = None
        auxiliary = ctx.deps.auxiliary_llm
        if use_llm and auxiliary is not None and candidates:
            try:
                classifications = await asyncio.to_thread(
                    classifyCanvasLinksWithLLM,
                    auxiliary,
                    assignment=assignment,
                    candidates=candidates,
                    query=str(query or "").strip(),
                )
            except Exception as error:
                llm_error = str(error)
        links: list[dict[str, Any]] = []
        for candidate in candidates:
            file_id = candidate.get("file_id")
            verified = False
            validation = {
                "canvas_file_exists": False,
                "course_id_matches_source_url": candidate.get("course_id_matches"),
            }
            file_meta = None
            if file_id is not None:
                try:
                    meta = await asyncio.to_thread(client.getFile, int(file_id))
                    validation["canvas_file_exists"] = True
                    if candidate.get("course_id_matches") is not False:
                        verified = True
                    else:
                        validation["error"] = "File URL course_id does not match the requested course_id."
                    file_meta = {
                        "id": meta.get("id"), "filename": meta.get("filename"),
                        "display_name": meta.get("display_name"), "size": meta.get("size"),
                        "content_type": meta.get("content_type"),
                    }
                except CanvasError as error:
                    validation["error"] = error.message
            classification = classifications.get(str(candidate.get("candidate_id")))
            semantic = {
                "role": classification.get("role", "unknown") if classification else candidate.get("rule_role", "unknown"),
                "confidence": classification.get("confidence", 0.0) if classification else candidate.get("rule_confidence", 0.0),
                "reason": classification.get("reason", "") if classification else candidate.get("rule_reason", ""),
                "source": "llm" if classification else "rules",
            }
            links.append({
                "candidate_id": candidate.get("candidate_id"), "kind": candidate.get("kind"),
                "file_id": file_id,
                "display_name": file_meta.get("display_name") if file_meta else candidate.get("title") or candidate.get("link_text"),
                "link_text": candidate.get("link_text"), "title": candidate.get("title"),
                "source": {"href": candidate.get("href"), "api_endpoint": candidate.get("api_endpoint"), "context": candidate.get("context")},
                "semantic": semantic, "verified": verified, "validation": validation, "file": file_meta,
            })
        return _json({
            "assignment_id": int(assignment_id), "course_id": int(course_id),
            "assignment_name": assignment.get("name"), "query": str(query or ""),
            "llm_used": bool(use_llm and auxiliary is not None and candidates),
            "llm_error": llm_error, "links": links,
        })

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def canvas_list_announcements(
        ctx: RunContext[PydanticRunDeps], course_id: int, limit: int = 20
    ) -> str:
        """List recent announcements for a Canvas course."""
        try:
            return _json(await asyncio.to_thread(
                _client(ctx).listAnnouncements, int(course_id), limit=max(1, min(int(limit), 100))
            ))
        except (CanvasError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def canvas_list_quizzes(ctx: RunContext[PydanticRunDeps], course_id: int) -> str:
        """List quizzes for a Canvas course."""
        try:
            return _json(await asyncio.to_thread(_client(ctx).listQuizzes, int(course_id)))
        except (CanvasError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def canvas_get_todo(ctx: RunContext[PydanticRunDeps]) -> str:
        """List the user's Canvas to-do items."""
        try:
            return _json(await asyncio.to_thread(_client(ctx).getTodo))
        except CanvasError as error:
            raise ToolFailed(error.message) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def canvas_list_files(
        ctx: RunContext[PydanticRunDeps], course_id: int, folder_id: int | None = None
    ) -> str:
        """List files in a Canvas course or folder."""
        try:
            return _json(await asyncio.to_thread(
                _client(ctx).listFiles, int(course_id), int(folder_id) if folder_id is not None else None
            ))
        except (CanvasError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def canvas_get_course_updates(ctx: RunContext[PydanticRunDeps], course_id: int) -> str:
        """Get recent announcements, assignments, and quizzes for a course."""
        try:
            return _json(await asyncio.to_thread(_client(ctx).getCourseUpdates, int(course_id)))
        except (CanvasError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool(sequential=True, metadata={'modes': ['session']})
    async def canvas_download_file(
        ctx: RunContext[PydanticRunDeps], file_id: int, target_path: str
    ) -> str:
        """Download a Canvas file into the Session workspace."""
        _authorize(ctx, "canvas_download_file", {"target_path": target_path}, "workspace_write")
        destination = _workspace_path(ctx, target_path)
        try:
            saved = await asyncio.to_thread(_client(ctx).downloadFile, int(file_id), str(destination))
        except (CanvasError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error
        return _json({"file_id": int(file_id), "saved_to": saved})

    @toolset.tool(sequential=True, metadata={'modes': ['session']})
    async def canvas_upload_submission_file(
        ctx: RunContext[PydanticRunDeps],
        course_id: int,
        assignment_id: int,
        file_path: str,
        upload_name: str | None = None,
    ) -> str:
        """Upload a workspace file to a Canvas assignment."""
        _authorize(ctx, "canvas_upload_submission_file", {"file_path": file_path}, "external_write", True)
        source = _workspace_path(ctx, file_path)
        try:
            uploaded = await asyncio.to_thread(
                _client(ctx).uploadSubmissionFile,
                int(course_id), int(assignment_id), str(source),
                upload_name=upload_name.strip() if upload_name else None,
            )
        except (CanvasError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error
        return _json({
            "course_id": int(course_id), "assignment_id": int(assignment_id),
            "source_path": file_path, "uploaded_file": uploaded,
        })

    @toolset.tool(sequential=True, metadata={'modes': ['session']})
    async def canvas_submit_assignment(
        ctx: RunContext[PydanticRunDeps],
        course_id: int,
        assignment_id: int,
        submission_type: str,
        body: str | None = None,
        url: str | None = None,
        file_ids: list[int] | None = None,
        comment: str | None = None,
    ) -> str:
        """Submit a Canvas assignment after explicit approval."""
        _authorize(ctx, "canvas_submit_assignment", {"submission_type": submission_type}, "external_write", True)
        try:
            submitted = await asyncio.to_thread(
                _client(ctx).submitAssignment,
                int(course_id), int(assignment_id), submission_type,
                body=body, url=url, file_ids=file_ids, comment=comment,
            )
        except (CanvasError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error
        return _json(submitted)

    return toolset
