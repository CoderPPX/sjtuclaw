"""Canvas LMS REST client (httpx, Bearer token).

A lean client over the Canvas API (tested against SJTU's oc.sjtu.edu.cn). It
handles auth, pagination (Link rel=next), and error mapping, returning compact
field-picked dicts so the agent can consume them without the heavy normalization
sjtu-agent's CLI report needed. Ported from sjtu_agent/canvas_client.py,
replacing ``requests`` with ``httpx`` to match sjtuclaw conventions.
"""

from __future__ import annotations

import json
import mimetypes
import re
from html import unescape
from pathlib import Path
from typing import Any

import httpx
from agent.providers.ProxyEnvironment import httpClientOptions


class CanvasError(Exception):
    """Raised on Canvas API errors (auth, HTTP, schema, transport)."""

    def __init__(self, code: str, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _stripHtml(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    text = unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\s+([,.;:!?，。；：！？])", r"\1", text)


def _truncate(value: str, limit: int = 280) -> str:
    value = (value or "").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"


def _jsonCompact(value: Any) -> str:
    return _truncate(json.dumps(value, ensure_ascii=False, separators=(",", ":")), 500)


def _nextLink(response: httpx.Response) -> str | None:
    """Parse the Canvas ``Link`` header for the rel=next URL (httpx has no
    ``.links`` attribute unlike requests)."""
    link = response.headers.get("link", "")
    if not link:
        return None
    # Format: <url>; rel="next", <url>; rel="last"
    for part in link.split(","):
        seg = part.strip()
        if 'rel="next"' in seg:
            m = re.match(r"<([^>]+)>", seg)
            if m:
                return m.group(1)
    return None


class CanvasClient:
    UPLOAD_STRATEGY = "user_files_v3_confirm_fallback"

    def __init__(self, base_url: str, token: str, timeout: float = 15.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        self.base_url = (base_url or "https://oc.sjtu.edu.cn").rstrip("/")
        self.token = (token or "").strip()
        self.timeout = timeout
        if not self.token:
            raise CanvasError(
                "missing_token",
                "Canvas token not configured. Set 'token' in config/canvas.json.",
            )
        self._client = httpx.Client(
            **httpClientOptions(transport=transport),
            base_url=self.base_url,
            headers={"Accept": "application/json"},
            event_hooks={"request": [self._authenticate]},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )
        # Canvas file uploads use a signed upload_url returned by the API. The
        # upload request must not carry the Canvas Bearer token, and redirects
        # must be observed so the Location header can be used to finalize the
        # upload back against Canvas.
        self._upload_client = httpx.Client(
            **httpClientOptions(transport=transport),
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()
        self._upload_client.close()

    # ── HTTP helpers ────────────────────────────────────────────────────────
    def _authenticate(self, request: httpx.Request) -> None:
        """Apply credentials to exact-origin HTTPS requests, including redirects."""
        request.headers.pop("Authorization", None)
        target, origin = request.url, httpx.URL(self.base_url)
        if (target.scheme == origin.scheme == "https"
                and target.host == origin.host and target.port == origin.port
                and not target.username and not target.password):
            request.headers["Authorization"] = f"Bearer {self.token}"

    def _errorMessage(self, payload: Any, fallback: str) -> str:
        if isinstance(payload, dict):
            for key in ("message", "error", "errors"):
                value = payload.get(key)
                if value:
                    if isinstance(value, (dict, list)):
                        return _jsonCompact(value)
                    return str(value)
        if isinstance(payload, list) and payload:
            return _jsonCompact(payload)
        if isinstance(payload, str) and payload.strip():
            return _truncate(payload, 500)
        return fallback

    def _displayPath(self, path: str) -> str:
        """Return an error-safe endpoint name without signed query parameters."""
        return path.split("?", 1)[0]

    def _getJson(self, path: str, params: dict | None = None) -> Any:
        display_path = self._displayPath(path)
        try:
            r = self._client.get(path, params=params or {})
        except httpx.TimeoutException as exc:
            raise CanvasError("timeout", f"Canvas GET timed out: {display_path}") from exc
        except httpx.HTTPError as exc:
            raise CanvasError(
                "request_error", f"Canvas GET failed at {display_path}: {exc}",
            ) from exc
        try:
            payload = r.json()
        except Exception as exc:
            raise CanvasError(
                "invalid_json", f"Canvas GET returned non-JSON: {display_path}",
                status_code=r.status_code,
            ) from exc
        if r.status_code in (401, 403):
            raise CanvasError(
                "invalid_token",
                f"Canvas token invalid or insufficient permission for GET {display_path}.",
                status_code=r.status_code,
            )
        if r.status_code >= 400:
            msg = self._errorMessage(payload, "Canvas request failed")
            raise CanvasError(
                "http_error",
                f"Canvas GET {display_path} failed: HTTP {r.status_code}: {msg}",
                status_code=r.status_code,
            )
        return payload

    def _postJson(
        self,
        path: str,
        *,
        data: dict | None = None,
        json_payload: dict | None = None,
        files: dict | None = None,
    ) -> Any:
        display_path = self._displayPath(path)
        try:
            r = self._client.post(path, data=data, json=json_payload, files=files)
        except httpx.TimeoutException as exc:
            raise CanvasError("timeout", f"Canvas POST timed out: {display_path}") from exc
        except httpx.HTTPError as exc:
            raise CanvasError(
                "request_error", f"Canvas POST failed at {display_path}: {exc}",
            ) from exc
        try:
            payload = r.json()
        except Exception as exc:
            raise CanvasError(
                "invalid_json", f"Canvas POST returned non-JSON: {display_path}",
                status_code=r.status_code,
            ) from exc
        if r.status_code in (401, 403):
            raise CanvasError(
                "invalid_token",
                f"Canvas token invalid or insufficient permission for POST {display_path}.",
                status_code=r.status_code,
            )
        if r.status_code >= 400:
            msg = self._errorMessage(payload, "Canvas request failed")
            raise CanvasError(
                "http_error",
                f"Canvas POST {display_path} failed: HTTP {r.status_code}: {msg}",
                status_code=r.status_code,
            )
        return payload

    def _uploadedFileIdFromLocation(self, location: str) -> int | None:
        try:
            path = httpx.URL(location).path
        except Exception:
            path = location.split("?", 1)[0]
        match = re.search(r"/api/v1/files/(\d+)/create_success/?$", path)
        return int(match.group(1)) if match else None

    def _getUploadedFileIfAvailable(self, file_id: int | None) -> dict | None:
        if file_id is None:
            return None
        try:
            payload = self._getJson(f"/api/v1/files/{file_id}")
        except CanvasError as exc:
            if exc.code == "invalid_token":
                raise
            return None
        if isinstance(payload, dict) and payload.get("id"):
            return payload
        return None

    def _confirmUploadLocation(self, location: str) -> Any:
        safe_location = location.strip()
        if not safe_location:
            raise CanvasError("unexpected_schema", "Canvas upload response missing Location header")
        if safe_location.startswith("/"):
            safe_location = str(httpx.URL(self.base_url).join(safe_location))
        file_id = self._uploadedFileIdFromLocation(safe_location)

        # Canvas' upload guide requires GET for forward compatibility, while
        # its own example still uses an empty POST. Some older/self-hosted
        # deployments only complete create_success with the latter. Prefer GET,
        # then verify whether a 4xx/5xx response nevertheless finalized the
        # file before trying the documented legacy POST form.
        try:
            return self._getJson(safe_location)
        except CanvasError as get_error:
            if get_error.code != "http_error":
                raise
            uploaded = self._getUploadedFileIfAvailable(file_id)
            if uploaded is not None:
                return uploaded

        try:
            payload = self._postJson(safe_location, data={})
        except CanvasError as post_error:
            uploaded = self._getUploadedFileIfAvailable(file_id)
            if uploaded is not None:
                return uploaded
            raise CanvasError(
                "upload_confirmation_error",
                "Canvas upload confirmation failed with both GET and POST at "
                f"{self._displayPath(safe_location)}: {post_error.message}",
                status_code=post_error.status_code,
            ) from post_error

        if isinstance(payload, dict) and payload.get("id"):
            return payload
        uploaded = self._getUploadedFileIfAvailable(file_id)
        if uploaded is not None:
            return uploaded
        raise CanvasError(
            "unexpected_schema",
            "Canvas upload confirmation returned no file object at "
            f"{self._displayPath(safe_location)}",
        )

    def _postUploadFile(
        self,
        upload_url: str,
        *,
        data: dict[str, Any],
        filename: str,
        file_handle: Any,
        content_type: str,
    ) -> Any:
        """POST file bytes to Canvas' signed upload URL without Canvas auth."""
        try:
            r = self._upload_client.post(
                upload_url,
                data={str(k): v for k, v in data.items()},
                files={"file": (filename, file_handle, content_type)},
            )
        except httpx.TimeoutException as exc:
            raise CanvasError("timeout", "Canvas file upload timed out") from exc
        except httpx.HTTPError as exc:
            raise CanvasError("request_error", f"Canvas file upload failed: {exc}") from exc

        payload: Any = None
        if r.content:
            try:
                payload = r.json()
            except Exception:
                payload = None

        if isinstance(payload, dict) and payload.get("id"):
            return payload

        location = r.headers.get("location")
        if location and (200 <= r.status_code < 400):
            return self._confirmUploadLocation(location)

        if r.status_code >= 400:
            if payload is None:
                payload = r.text
            msg = self._errorMessage(payload, "Canvas file upload failed")
            raise CanvasError(
                "upload_error",
                f"Canvas file upload failed: HTTP {r.status_code}: {msg}",
                status_code=r.status_code,
            )

        if payload is not None:
            return payload
        raise CanvasError(
            "unexpected_schema",
            f"Canvas upload returned HTTP {r.status_code} without file JSON or Location header",
            status_code=r.status_code,
        )

    def _getAllPages(self, path: str, params: dict | None = None, max_pages: int = 20) -> list:
        items: list = []
        # Start with a relative path under base_url; follow absolute next URLs.
        url: str | None = path
        cur_params: dict | None = params
        pages = 0
        while url and pages < max_pages:
            r = self._client.get(url, params=cur_params)
            # Reuse the error mapping from _getJson by validating here.
            try:
                payload = r.json()
            except Exception as exc:
                raise CanvasError(
                    "invalid_json", f"Canvas returned non-JSON: {url}",
                    status_code=r.status_code,
                ) from exc
            if r.status_code in (401, 403):
                raise CanvasError("invalid_token", "Canvas token invalid.", status_code=r.status_code)
            if r.status_code >= 400:
                msg = payload.get("message") if isinstance(payload, dict) else str(payload)
                raise CanvasError("http_error", str(msg or "Canvas request failed"), status_code=r.status_code)
            if not isinstance(payload, list):
                raise CanvasError("unexpected_schema", f"Canvas list endpoint returned {type(payload).__name__}: {url}")
            items.extend(payload)
            url = _nextLink(r)
            cur_params = None  # next URL already carries its own query string
            pages += 1
        return items

    # ── Public API (compact field-picked results) ───────────────────────────
    def listCourses(self) -> list[dict]:
        raw = self._getAllPages("/api/v1/courses", {
            "enrollment_state": "active", "enrollment_type": "student", "per_page": 100,
        })
        out: list[dict] = []
        for c in raw:
            if not isinstance(c, dict) or not c.get("id"):
                continue
            term = c.get("term") or {}
            out.append({
                "id": c.get("id"),
                "name": c.get("name"),
                "course_code": c.get("course_code"),
                "term": term.get("name") if isinstance(term, dict) else None,
                "html_url": c.get("html_url"),
            })
        return out

    def listAssignments(self, course_id: int) -> list[dict]:
        raw = self._getAllPages(
            f"/api/v1/courses/{course_id}/assignments",
            {"per_page": 100, "order_by": "due_at", "include[]": "submission"},
        )
        out: list[dict] = []
        for a in raw:
            if not isinstance(a, dict):
                continue
            out.append({
                "id": a.get("id"),
                "name": a.get("name"),
                "due_at": a.get("due_at"),
                "html_url": a.get("html_url"),
                "points_possible": a.get("points_possible"),
                "submission_types": a.get("submission_types"),
                "workflow_state": a.get("workflow_state"),
                "has_submitted_submissions": a.get("has_submitted_submissions"),
            })
        return out

    def getAssignmentDetail(self, course_id: int, assignment_id: int) -> dict:
        payload = self._getJson(
            f"/api/v1/courses/{course_id}/assignments/{assignment_id}",
            {"include[]": "submission"},
        )
        if not isinstance(payload, dict):
            raise CanvasError("unexpected_schema", "assignment endpoint returned non-object")
        submission = payload.get("submission")
        if isinstance(submission, dict):
            picked_submission = {
                "id": submission.get("id"),
                "workflow_state": submission.get("workflow_state"),
                "submitted_at": submission.get("submitted_at"),
                "submission_type": submission.get("submission_type"),
                "score": submission.get("score"),
                "grade": submission.get("grade"),
                "attempt": submission.get("attempt"),
                "attachments": submission.get("attachments"),
            }
        else:
            picked_submission = None
        return {
            "id": payload.get("id"),
            "course_id": course_id,
            "name": payload.get("name"),
            "description_html": payload.get("description"),
            "description_text": _stripHtml(payload.get("description", "")),
            "due_at": payload.get("due_at"),
            "unlock_at": payload.get("unlock_at"),
            "lock_at": payload.get("lock_at"),
            "html_url": payload.get("html_url"),
            "points_possible": payload.get("points_possible"),
            "submission_types": payload.get("submission_types"),
            "allowed_extensions": payload.get("allowed_extensions"),
            "allowed_attempts": payload.get("allowed_attempts"),
            "workflow_state": payload.get("workflow_state"),
            "has_submitted_submissions": payload.get("has_submitted_submissions"),
            "submission": picked_submission,
        }

    def listAnnouncements(self, course_id: int, limit: int = 20) -> list[dict]:
        safe = max(1, min(int(limit or 20), 100))
        payload = self._getJson("/api/v1/announcements", {
            "context_codes[]": f"course_{course_id}", "per_page": safe,
        })
        if not isinstance(payload, list):
            raise CanvasError("unexpected_schema", "announcements endpoint returned non-list")
        out: list[dict] = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            out.append({
                "id": item.get("id"),
                "title": item.get("title"),
                "posted_at": item.get("posted_at"),
                "html_url": item.get("html_url"),
                "message": _truncate(_stripHtml(item.get("message", ""))),
            })
        return out[:safe]

    def listQuizzes(self, course_id: int) -> list[dict]:
        raw = self._getAllPages(f"/api/v1/courses/{course_id}/quizzes", {"per_page": 100})
        out: list[dict] = []
        for q in raw:
            if not isinstance(q, dict):
                continue
            out.append({
                "id": q.get("id"),
                "title": q.get("title"),
                "due_at": q.get("due_at"),
                "html_url": q.get("html_url"),
                "quiz_type": q.get("quiz_type"),
                "points_possible": q.get("points_possible"),
            })
        return out

    def getTodo(self) -> list[dict]:
        payload = self._getJson("/api/v1/users/self/todo", {})
        if not isinstance(payload, list):
            raise CanvasError("unexpected_schema", "todo endpoint returned non-list")
        out: list[dict] = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            a = item.get("assignment") or {}
            c = item.get("course") or {}
            out.append({
                "assignment_id": a.get("id"),
                "name": a.get("name"),
                "due_at": a.get("due_at"),
                "html_url": a.get("html_url"),
                "course_id": c.get("id"),
                "course_name": c.get("name"),
                "needs_grading_count": item.get("needs_grading_count"),
            })
        return out

    def listFolders(self, course_id: int) -> list[dict]:
        raw = self._getAllPages(f"/api/v1/courses/{course_id}/folders", {"per_page": 100})
        out: list[dict] = []
        for f in raw:
            if not isinstance(f, dict):
                continue
            out.append({
                "id": f.get("id"),
                "name": f.get("name"),
                "full_name": f.get("full_name"),
                "files_count": f.get("files_count"),
                "folders_url": f.get("folders_url"),
            })
        return out

    def listFiles(self, course_id: int, folder_id: int | None = None) -> list[dict]:
        if folder_id is not None:
            path = f"/api/v1/folders/{folder_id}/files"
        else:
            path = f"/api/v1/courses/{course_id}/files"
        raw = self._getAllPages(path, {"per_page": 100})
        out: list[dict] = []
        for fl in raw:
            if not isinstance(fl, dict):
                continue
            out.append({
                "id": fl.get("id"),
                "filename": fl.get("filename"),
                "display_name": fl.get("display_name"),
                "size": fl.get("size"),
                "modified_at": fl.get("modified_at"),
                "content_type": fl.get("content-type"),
                "url": fl.get("url"),
            })
        return out

    def getFile(self, file_id: int) -> dict:
        payload = self._getJson(f"/api/v1/files/{file_id}")
        if not isinstance(payload, dict):
            raise CanvasError("unexpected_schema", "file endpoint returned non-object")
        return {
            "id": payload.get("id"),
            "filename": payload.get("filename"),
            "display_name": payload.get("display_name"),
            "size": payload.get("size"),
            "content_type": payload.get("content-type"),
            "url": payload.get("url"),
        }

    def downloadFile(self, file_id: int, dest_path: str) -> str:
        """Download a Canvas file to *dest_path* (absolute). Returns the path.

        Step 1: get file metadata for the download URL. Step 2: stream-download.
        The request hook authenticates only the Canvas HTTPS origin; external
        CDN and pre-signed storage URLs receive no Canvas credentials.
        """
        meta = self.getFile(file_id)
        url = meta.get("url")
        if not url:
            raise CanvasError("no_download_url", f"File {file_id} has no download URL")
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self._client.stream("GET", url) as r:
                if r.status_code in (401, 403):
                    raise CanvasError("invalid_token", "Canvas token invalid.", status_code=r.status_code)
                if r.status_code >= 400:
                    raise CanvasError("download_error", f"Download failed: HTTP {r.status_code}")
                with open(dest, "wb") as fh:
                    for chunk in r.iter_bytes(8192):
                        fh.write(chunk)
        except httpx.HTTPError as exc:
            raise CanvasError("download_error", f"Download failed: {exc}") from exc
        return str(dest)

    def uploadSubmissionFile(
        self,
        course_id: int,
        assignment_id: int,
        file_path: str,
        *,
        upload_name: str | None = None,
    ) -> dict:
        """Upload a local file for an assignment submission and return the Canvas file object."""
        src = Path(file_path)
        if not src.is_file():
            raise CanvasError("file_not_found", f"File does not exist: {file_path}")
        filename = (upload_name or src.name).strip()
        if not filename:
            raise CanvasError("invalid_filename", "upload_name cannot be empty")
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        init = self._postJson(
            "/api/v1/users/self/files",
            data={
                "name": filename,
                "size": str(src.stat().st_size),
                "content_type": content_type,
                # Preserve existing files with the same display name. The
                # returned user-file ID is submitted explicitly afterward.
                "on_duplicate": "rename",
            },
        )
        if not isinstance(init, dict):
            raise CanvasError("unexpected_schema", "Canvas upload init returned non-object")
        upload_url = init.get("upload_url")
        upload_params = init.get("upload_params") or {}
        if not upload_url or not isinstance(upload_params, dict):
            raise CanvasError("unexpected_schema", "Canvas upload init missing upload_url/upload_params")
        try:
            with open(src, "rb") as fh:
                payload = self._postUploadFile(
                    str(upload_url),
                    data=upload_params,
                    filename=filename,
                    file_handle=fh,
                    content_type=content_type,
                )
        except OSError as exc:
            raise CanvasError("file_read_error", f"Could not read file: {file_path}") from exc
        if isinstance(payload, dict) and "location" in payload and "id" not in payload:
            payload = self._getJson(str(payload["location"]))
        if not isinstance(payload, dict) or not payload.get("id"):
            raise CanvasError("unexpected_schema", "Canvas upload did not return a file object")
        return {
            "id": payload.get("id"),
            "filename": payload.get("filename"),
            "display_name": payload.get("display_name"),
            "size": payload.get("size"),
            "content_type": payload.get("content-type") or payload.get("content_type"),
            "url": payload.get("url"),
        }

    def submitAssignment(
        self,
        course_id: int,
        assignment_id: int,
        submission_type: str,
        *,
        body: str | None = None,
        url: str | None = None,
        file_ids: list[int] | None = None,
        comment: str | None = None,
    ) -> dict:
        allowed = {"online_text_entry", "online_url", "online_upload"}
        if submission_type not in allowed:
            raise CanvasError(
                "invalid_submission_type",
                "submission_type must be one of online_text_entry, online_url, online_upload.",
            )
        data: dict[str, Any] = {"submission[submission_type]": submission_type}
        if submission_type == "online_text_entry":
            if not body:
                raise CanvasError("missing_body", "body is required for online_text_entry.")
            data["submission[body]"] = body
        elif submission_type == "online_url":
            if not url:
                raise CanvasError("missing_url", "url is required for online_url.")
            data["submission[url]"] = url
        elif submission_type == "online_upload":
            safe_file_ids = [int(fid) for fid in (file_ids or [])]
            if not safe_file_ids:
                raise CanvasError("missing_file_ids", "file_ids is required for online_upload.")
            data["submission[file_ids][]"] = [str(fid) for fid in safe_file_ids]
        if comment:
            data["comment[text_comment]"] = comment
        payload = self._postJson(
            f"/api/v1/courses/{course_id}/assignments/{assignment_id}/submissions",
            data=data,
        )
        if not isinstance(payload, dict):
            raise CanvasError("unexpected_schema", "submission endpoint returned non-object")
        return {
            "id": payload.get("id"),
            "assignment_id": payload.get("assignment_id"),
            "course_id": course_id,
            "user_id": payload.get("user_id"),
            "workflow_state": payload.get("workflow_state"),
            "submitted_at": payload.get("submitted_at"),
            "submission_type": payload.get("submission_type"),
            "attempt": payload.get("attempt"),
            "attachments": payload.get("attachments"),
            "html_url": payload.get("html_url"),
        }

    def getCourseUpdates(self, course_id: int) -> dict:
        """Aggregate recent announcements + assignments + quizzes for a course."""
        return {
            "course_id": course_id,
            "announcements": self.listAnnouncements(course_id, limit=5),
            "assignments": self.listAssignments(course_id),
            "quizzes": self.listQuizzes(course_id),
        }
