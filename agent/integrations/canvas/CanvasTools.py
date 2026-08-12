"""Canvas LMS tools (mirror agent/shuiyuan/ShuiyuanTools.py).

Each tool wraps one CanvasClient method as a sjtuclaw ``Tool``. Read-only tools
list/fetch Canvas data; ``DownloadFileTool`` is ``write`` and resolves the
target path through the session's PathResolver so downloads land inside the
workspace sandbox. Errors (CanvasError / PathResolverError / bad args) become
``ToolResult(is_error=True)`` rather than raising into the agent loop.
"""

from __future__ import annotations

import json
from typing import Any

from agent.integrations.canvas.CanvasLinks import (
    classifyCanvasLinksWithLLM,
    extractCanvasLinkCandidates,
)
from agent.integrations.canvas.CanvasClient import CanvasClient, CanvasError
from agent.providers.LLMClient import LLMClient
from agent.tools.Tool import Tool
from agent.tools.ToolCall import ToolCall
from agent.tools.ToolDefinition import ToolDefinition, SAFETY_READ_ONLY, SAFETY_WRITE
from agent.tools.ToolResult import ToolResult
from agent.workspace.PathResolver import PathResolverError
from agent.workspace.WorkspaceManager import WorkspaceManager


def _ok(tool_call: ToolCall, name: str, data: Any) -> ToolResult:
    return ToolResult(
        tool_call_id=tool_call.toolCallId,
        tool_name=name,
        result=json.dumps(data, ensure_ascii=False, indent=2),
    )


def _err(tool_call: ToolCall, name: str, message: str) -> ToolResult:
    return ToolResult(
        tool_call_id=tool_call.toolCallId,
        tool_name=name,
        result=message,
        is_error=True,
    )


def _needWorkspace(tool_call: ToolCall, name: str, wm: WorkspaceManager) -> ToolResult | None:
    """Return an error result if the session has no workspace, else None."""
    if wm.getWorkspace(tool_call.sessionId) is None:
        return _err(tool_call, name, "No workspace bound to this session.")
    return None


class ListCoursesTool(Tool):
    def __init__(self, client: CanvasClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="canvas_list_courses",
            safety_level=SAFETY_READ_ONLY,
            description="List the user's active Canvas courses.",
            parameters={"type": "object", "properties": {}},
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            return _ok(tool_call, "canvas_list_courses", self._client.listCourses())
        except CanvasError as e:
            return _err(tool_call, "canvas_list_courses", e.message)


class ListAssignmentsTool(Tool):
    def __init__(self, client: CanvasClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="canvas_list_assignments",
            safety_level=SAFETY_READ_ONLY,
            description="List assignments for a Canvas course.",
            parameters={
                "type": "object",
                "properties": {"course_id": {"type": "integer", "description": "Canvas course ID"}},
                "required": ["course_id"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            course_id = int(tool_call.arguments.get("course_id"))
        except (TypeError, ValueError):
            return _err(tool_call, "canvas_list_assignments", "course_id is required (integer).")
        try:
            return _ok(tool_call, "canvas_list_assignments", self._client.listAssignments(course_id))
        except CanvasError as e:
            return _err(tool_call, "canvas_list_assignments", e.message)


class GetAssignmentDetailTool(Tool):
    def __init__(self, client: CanvasClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="canvas_get_assignment_detail",
            safety_level=SAFETY_READ_ONLY,
            description=(
                "Get detailed Canvas assignment metadata, including description HTML/text, "
                "due dates, submission types, allowed extensions, and current submission summary. "
                "Does not extract links from the HTML."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "course_id": {"type": "integer", "description": "Canvas course ID"},
                    "assignment_id": {"type": "integer", "description": "Canvas assignment ID"},
                },
                "required": ["course_id", "assignment_id"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            course_id = int(tool_call.arguments.get("course_id"))
            assignment_id = int(tool_call.arguments.get("assignment_id"))
        except (TypeError, ValueError):
            return _err(
                tool_call,
                "canvas_get_assignment_detail",
                "course_id and assignment_id are required (integers).",
            )
        try:
            return _ok(
                tool_call,
                "canvas_get_assignment_detail",
                self._client.getAssignmentDetail(course_id, assignment_id),
            )
        except CanvasError as e:
            return _err(tool_call, "canvas_get_assignment_detail", e.message)


class ExtractAssignmentLinksTool(Tool):
    def __init__(self, client: CanvasClient, llm_client: LLMClient | None = None) -> None:
        self._client = client
        self._llm_client = llm_client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="canvas_extract_assignment_links",
            safety_level=SAFETY_READ_ONLY,
            description=(
                "Extract and classify links from a Canvas assignment description. "
                "Uses deterministic parsing for candidate file IDs, optional LLM semantics "
                "for roles such as starter_code/requirement_doc, and Canvas API validation. "
                "Does not download files."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "course_id": {"type": "integer", "description": "Canvas course ID"},
                    "assignment_id": {"type": "integer", "description": "Canvas assignment ID"},
                    "query": {
                        "type": "string",
                        "description": "Optional user intent, e.g. 'download lab1.zip'.",
                    },
                    "use_llm": {
                        "type": "boolean",
                        "description": "Whether to use the configured LLM for semantic classification (default true).",
                    },
                },
                "required": ["course_id", "assignment_id"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            course_id = int(tool_call.arguments.get("course_id"))
            assignment_id = int(tool_call.arguments.get("assignment_id"))
        except (TypeError, ValueError):
            return _err(
                tool_call,
                "canvas_extract_assignment_links",
                "course_id and assignment_id are required (integers).",
            )
        query = str(tool_call.arguments.get("query") or "").strip()
        use_llm = tool_call.arguments.get("use_llm", True) is not False
        try:
            assignment = self._client.getAssignmentDetail(course_id, assignment_id)
            candidates = extractCanvasLinkCandidates(
                str(assignment.get("description_html") or ""),
                course_id,
            )
        except CanvasError as e:
            return _err(tool_call, "canvas_extract_assignment_links", e.message)

        llm_classifications: dict[str, dict[str, Any]] = {}
        llm_error: str | None = None
        if use_llm and self._llm_client is not None and candidates:
            try:
                llm_classifications = classifyCanvasLinksWithLLM(
                    self._llm_client,
                    assignment=assignment,
                    candidates=candidates,
                    query=query,
                )
            except Exception as e:
                llm_error = str(e)

        links: list[dict[str, Any]] = []
        for c in candidates:
            file_id = c.get("file_id")
            verified = False
            validation: dict[str, Any] = {
                "canvas_file_exists": False,
                "course_id_matches_source_url": c.get("course_id_matches"),
            }
            file_meta: dict[str, Any] | None = None
            if file_id is not None:
                try:
                    meta = self._client.getFile(int(file_id))
                    validation["canvas_file_exists"] = True
                    if c.get("course_id_matches") is not False:
                        verified = True
                    else:
                        validation["error"] = "File URL course_id does not match the requested course_id."
                    file_meta = {
                        "id": meta.get("id"),
                        "filename": meta.get("filename"),
                        "display_name": meta.get("display_name"),
                        "size": meta.get("size"),
                        "content_type": meta.get("content_type"),
                    }
                except CanvasError as e:
                    validation["error"] = e.message

            cls = llm_classifications.get(str(c.get("candidate_id")))
            if cls:
                semantic = {
                    "role": cls.get("role", "unknown"),
                    "confidence": cls.get("confidence", 0.0),
                    "reason": cls.get("reason", ""),
                    "source": "llm",
                }
            else:
                semantic = {
                    "role": c.get("rule_role", "unknown"),
                    "confidence": c.get("rule_confidence", 0.0),
                    "reason": c.get("rule_reason", ""),
                    "source": "rules",
                }

            links.append({
                "candidate_id": c.get("candidate_id"),
                "kind": c.get("kind"),
                "file_id": file_id,
                "display_name": (
                    file_meta.get("display_name") if file_meta else c.get("title") or c.get("link_text")
                ),
                "link_text": c.get("link_text"),
                "title": c.get("title"),
                "source": {
                    "href": c.get("href"),
                    "api_endpoint": c.get("api_endpoint"),
                    "context": c.get("context"),
                },
                "semantic": semantic,
                "verified": verified,
                "validation": validation,
                "file": file_meta,
            })

        return _ok(
            tool_call,
            "canvas_extract_assignment_links",
            {
                "assignment_id": assignment_id,
                "course_id": course_id,
                "assignment_name": assignment.get("name"),
                "query": query,
                "llm_used": bool(use_llm and self._llm_client is not None and candidates),
                "llm_error": llm_error,
                "links": links,
            },
        )


class ListAnnouncementsTool(Tool):
    def __init__(self, client: CanvasClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="canvas_list_announcements",
            safety_level=SAFETY_READ_ONLY,
            description="List recent announcements for a Canvas course.",
            parameters={
                "type": "object",
                "properties": {
                    "course_id": {"type": "integer"},
                    "limit": {"type": "integer", "description": "Max items (default 20, max 100)"},
                },
                "required": ["course_id"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            course_id = int(tool_call.arguments.get("course_id"))
        except (TypeError, ValueError):
            return _err(tool_call, "canvas_list_announcements", "course_id is required (integer).")
        limit = tool_call.arguments.get("limit", 20)
        try:
            return _ok(tool_call, "canvas_list_announcements",
                       self._client.listAnnouncements(course_id, limit=int(limit) if limit else 20))
        except CanvasError as e:
            return _err(tool_call, "canvas_list_announcements", e.message)


class ListQuizzesTool(Tool):
    def __init__(self, client: CanvasClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="canvas_list_quizzes",
            safety_level=SAFETY_READ_ONLY,
            description="List quizzes for a Canvas course.",
            parameters={
                "type": "object",
                "properties": {"course_id": {"type": "integer"}},
                "required": ["course_id"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            course_id = int(tool_call.arguments.get("course_id"))
        except (TypeError, ValueError):
            return _err(tool_call, "canvas_list_quizzes", "course_id is required (integer).")
        try:
            return _ok(tool_call, "canvas_list_quizzes", self._client.listQuizzes(course_id))
        except CanvasError as e:
            return _err(tool_call, "canvas_list_quizzes", e.message)


class GetTodoTool(Tool):
    def __init__(self, client: CanvasClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="canvas_get_todo",
            safety_level=SAFETY_READ_ONLY,
            description="List the user's Canvas to-do items (upcoming assignments across courses).",
            parameters={"type": "object", "properties": {}},
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            return _ok(tool_call, "canvas_get_todo", self._client.getTodo())
        except CanvasError as e:
            return _err(tool_call, "canvas_get_todo", e.message)


class ListFilesTool(Tool):
    def __init__(self, client: CanvasClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="canvas_list_files",
            safety_level=SAFETY_READ_ONLY,
            description="List files in a Canvas course (or a specific folder).",
            parameters={
                "type": "object",
                "properties": {
                    "course_id": {"type": "integer"},
                    "folder_id": {"type": "integer", "description": "Optional folder ID"},
                },
                "required": ["course_id"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            course_id = int(tool_call.arguments.get("course_id"))
        except (TypeError, ValueError):
            return _err(tool_call, "canvas_list_files", "course_id is required (integer).")
        folder_id = tool_call.arguments.get("folder_id")
        try:
            return _ok(tool_call, "canvas_list_files",
                       self._client.listFiles(course_id, int(folder_id) if folder_id else None))
        except CanvasError as e:
            return _err(tool_call, "canvas_list_files", e.message)


class GetCourseUpdatesTool(Tool):
    def __init__(self, client: CanvasClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="canvas_get_course_updates",
            safety_level=SAFETY_READ_ONLY,
            description="Get recent announcements + assignments + quizzes for a Canvas course.",
            parameters={
                "type": "object",
                "properties": {"course_id": {"type": "integer"}},
                "required": ["course_id"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            course_id = int(tool_call.arguments.get("course_id"))
        except (TypeError, ValueError):
            return _err(tool_call, "canvas_get_course_updates", "course_id is required (integer).")
        try:
            return _ok(tool_call, "canvas_get_course_updates", self._client.getCourseUpdates(course_id))
        except CanvasError as e:
            return _err(tool_call, "canvas_get_course_updates", e.message)


class DownloadFileTool(Tool):
    def __init__(self, client: CanvasClient, workspace_manager: WorkspaceManager) -> None:
        self._client = client
        self._wm = workspace_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="canvas_download_file",
            safety_level=SAFETY_WRITE,
            description="Download a Canvas file by file ID into the session workspace.",
            parameters={
                "type": "object",
                "properties": {
                    "file_id": {"type": "integer", "description": "Canvas file ID"},
                    "target_path": {"type": "string", "description": "Relative path inside the workspace"},
                },
                "required": ["file_id", "target_path"],
            },
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        missing = _needWorkspace(tool_call, "canvas_download_file", self._wm)
        if missing is not None:
            return missing
        try:
            file_id = int(tool_call.arguments.get("file_id"))
            target_path = str(tool_call.arguments.get("target_path", "")).strip()
        except (TypeError, ValueError):
            return _err(tool_call, "canvas_download_file", "file_id (integer) and target_path (string) are required.")
        if not target_path:
            return _err(tool_call, "canvas_download_file", "target_path is required.")
        resolver = self._wm.getResolver(tool_call.sessionId)
        if resolver is None:
            return _err(tool_call, "canvas_download_file", "No workspace resolver for this session.")
        try:
            dest = resolver.resolve(target_path)
        except PathResolverError as e:
            return _err(tool_call, "canvas_download_file", str(e))
        try:
            saved = self._client.downloadFile(file_id, str(dest))
        except CanvasError as e:
            return _err(tool_call, "canvas_download_file", e.message)
        return _ok(tool_call, "canvas_download_file", {"file_id": file_id, "saved_to": saved})


class UploadSubmissionFileTool(Tool):
    def __init__(self, client: CanvasClient, workspace_manager: WorkspaceManager) -> None:
        self._client = client
        self._wm = workspace_manager

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="canvas_upload_submission_file",
            safety_level=SAFETY_WRITE,
            description=(
                "Upload a file from the session workspace to Canvas for a specific assignment. "
                "Returns the Canvas file ID to pass into canvas_submit_assignment."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "course_id": {"type": "integer", "description": "Canvas course ID"},
                    "assignment_id": {"type": "integer", "description": "Canvas assignment ID"},
                    "file_path": {"type": "string", "description": "Relative file path inside the workspace"},
                    "upload_name": {"type": "string", "description": "Optional filename shown on Canvas"},
                },
                "required": ["course_id", "assignment_id", "file_path"],
            },
        )

    def approvalHint(self, arguments: dict[str, Any]) -> str:
        return (
            f"upload workspace file '{arguments.get('file_path')}' "
            f"to Canvas course {arguments.get('course_id')} assignment {arguments.get('assignment_id')}"
        )

    def execute(self, tool_call: ToolCall) -> ToolResult:
        missing = _needWorkspace(tool_call, "canvas_upload_submission_file", self._wm)
        if missing is not None:
            return missing
        try:
            course_id = int(tool_call.arguments.get("course_id"))
            assignment_id = int(tool_call.arguments.get("assignment_id"))
            file_path = str(tool_call.arguments.get("file_path", "")).strip()
            upload_name_arg = tool_call.arguments.get("upload_name")
            upload_name = str(upload_name_arg).strip() if upload_name_arg else None
        except (TypeError, ValueError):
            return _err(
                tool_call,
                "canvas_upload_submission_file",
                "course_id, assignment_id (integers) and file_path (string) are required.",
            )
        if not file_path:
            return _err(tool_call, "canvas_upload_submission_file", "file_path is required.")
        resolver = self._wm.getResolver(tool_call.sessionId)
        if resolver is None:
            return _err(tool_call, "canvas_upload_submission_file", "No workspace resolver for this session.")
        try:
            src = resolver.resolve(file_path)
        except PathResolverError as e:
            return _err(tool_call, "canvas_upload_submission_file", str(e))
        try:
            uploaded = self._client.uploadSubmissionFile(
                course_id, assignment_id, str(src), upload_name=upload_name,
            )
        except CanvasError as e:
            return _err(tool_call, "canvas_upload_submission_file", e.message)
        return _ok(
            tool_call,
            "canvas_upload_submission_file",
            {
                "course_id": course_id,
                "assignment_id": assignment_id,
                "source_path": file_path,
                "uploaded_file": uploaded,
            },
        )


class SubmitAssignmentTool(Tool):
    def __init__(self, client: CanvasClient) -> None:
        self._client = client

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="canvas_submit_assignment",
            safety_level=SAFETY_WRITE,
            description=(
                "Submit a Canvas assignment using online_text_entry, online_url, or online_upload. "
                "For online_upload, first call canvas_upload_submission_file and pass its file ID."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "course_id": {"type": "integer", "description": "Canvas course ID"},
                    "assignment_id": {"type": "integer", "description": "Canvas assignment ID"},
                    "submission_type": {
                        "type": "string",
                        "enum": ["online_text_entry", "online_url", "online_upload"],
                    },
                    "body": {"type": "string", "description": "Required for online_text_entry"},
                    "url": {"type": "string", "description": "Required for online_url"},
                    "file_ids": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "Required for online_upload; Canvas file IDs from upload tool",
                    },
                    "comment": {"type": "string", "description": "Optional submission comment"},
                },
                "required": ["course_id", "assignment_id", "submission_type"],
            },
        )

    def approvalHint(self, arguments: dict[str, Any]) -> str:
        stype = arguments.get("submission_type")
        target = f"Canvas course {arguments.get('course_id')} assignment {arguments.get('assignment_id')}"
        if stype == "online_upload":
            return f"submit uploaded file IDs {arguments.get('file_ids')} to {target}"
        if stype == "online_url":
            return f"submit URL '{arguments.get('url')}' to {target}"
        return f"submit text entry ({len(str(arguments.get('body') or ''))} chars) to {target}"

    def execute(self, tool_call: ToolCall) -> ToolResult:
        try:
            course_id = int(tool_call.arguments.get("course_id"))
            assignment_id = int(tool_call.arguments.get("assignment_id"))
            submission_type = str(tool_call.arguments.get("submission_type", "")).strip()
        except (TypeError, ValueError):
            return _err(
                tool_call,
                "canvas_submit_assignment",
                "course_id, assignment_id (integers) and submission_type are required.",
            )
        raw_file_ids = tool_call.arguments.get("file_ids")
        try:
            file_ids = [int(x) for x in raw_file_ids] if isinstance(raw_file_ids, list) else None
        except (TypeError, ValueError):
            return _err(tool_call, "canvas_submit_assignment", "file_ids must be a list of integers.")
        try:
            submitted = self._client.submitAssignment(
                course_id,
                assignment_id,
                submission_type,
                body=tool_call.arguments.get("body"),
                url=tool_call.arguments.get("url"),
                file_ids=file_ids,
                comment=tool_call.arguments.get("comment"),
            )
        except CanvasError as e:
            return _err(tool_call, "canvas_submit_assignment", e.message)
        return _ok(tool_call, "canvas_submit_assignment", submitted)
