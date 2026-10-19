"""course.sjtu.plus (选课社区) HTTP client - read-only, Bearer API key.

Authentication: ``Authorization: Bearer jc_...`` header with a user-created
API key (official programmatic channel - no session cookie / CSRF needed).
A lazy ``warmUp()`` GET of ``/`` absorbs the Aliyun ESA WAF challenge cookies
(``acw_tc`` / ``cdn_sec_tc``) into the shared cookie jar before API calls.

Concurrency: the client is shared across runs (``PydanticRunDeps``), so every
public method serializes on an internal ``threading.Lock``; private helpers
assume the lock is already held and never re-acquire it (no deadlock).
Tools call these methods via ``asyncio.to_thread``, so the lock contends in
worker threads and never blocks the event loop.
"""

from __future__ import annotations

import threading
from typing import Any
import json

import httpx
from agent.providers.ProxyEnvironment import httpClientOptions

DEFAULT_JCOURSE_BASE_URL = "https://course.sjtu.plus"
_BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


class JCourseError(Exception):
    """Raised for HTTP/parse/session errors from course.sjtu.plus."""

    def __init__(self, code: str, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _pickCourse(item: dict[str, Any]) -> dict[str, Any]:
    """Return a compact field-picked course dict."""
    teacher = item.get("main_teacher") or {}
    rating = item.get("rating") or {}
    return {
        "id": item.get("id"),
        "code": item.get("code"),
        "name": item.get("name"),
        "credit": item.get("credit"),
        "department": item.get("department"),
        "language": item.get("language"),
        "last_semester": item.get("last_semester"),
        "main_teacher": {
            "id": teacher.get("id"),
            "code": teacher.get("code"),
            "name": teacher.get("name"),
            "department": teacher.get("department"),
            "title": teacher.get("title"),
        },
        "rating": {
            "count": rating.get("count"),
            "avg": rating.get("avg"),
            "score": rating.get("score"),
            "distribution": rating.get("distribution"),
        },
    }


def _pickReview(item: dict[str, Any]) -> dict[str, Any]:
    """Return a compact field-picked review dict (score is a string)."""
    vote = item.get("vote") or {}
    return {
        "id": item.get("id"),
        "course_id": item.get("course_id"),
        "semester": item.get("semester"),
        "score": item.get("score"),
        "rating": item.get("rating"),
        "content": item.get("content"),
        "vote": {
            "like_count": vote.get("like_count"),
            "dislike_count": vote.get("dislike_count"),
        },
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
    }


class JCourseClient:
    """Read-only client for the course.sjtu.plus API."""

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_JCOURSE_BASE_URL,
        timeout: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip() or api_key.strip().startswith("YOUR_"):
            raise JCourseError(
                "missing_key",
                "course.sjtu.plus API key not configured; open 设置→认证 and paste a jc_... key",
            )
        self._base_url = base_url.rstrip("/")
        if not self._base_url.startswith(("http://", "https://")):
            raise JCourseError(
                "invalid_base_url",
                f"course.sjtu.plus base_url 必须以 http(s):// 开头,当前为 {self._base_url!r}"
                " (检查 config/sjtu.json 的 jcourse.base_url)",
            )
        self._api_key = api_key.strip()
        self._lock = threading.Lock()
        self._warmed = False
        self._client = httpx.Client(
            **httpClientOptions(transport=transport),
            base_url=self._base_url,
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Accept": "application/json",
                "User-Agent": _BROWSER_UA,
            },
            follow_redirects=True,
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        """Close the underlying HTTP client."""
        with self._lock:
            self._client.close()

    # ── public API (each serializes on the lock) ────────────────────────

    def warmUp(self) -> None:
        """GET / once to absorb the WAF challenge cookies (idempotent, lazy)."""
        with self._lock:
            self._warmUpLocked()

    def getCurrentUser(self) -> dict[str, Any]:
        """GET /api/auth/me - returns {id, username, email, role}."""
        with self._lock:
            self._warmUpLocked()
            return self._getJson("/api/auth/me")

    def searchCourses(self, query: str, page_size: int = 20, page: int = 1) -> list[dict[str, Any]]:
        """GET /api/course/?q= - search courses by name/code."""
        with self._lock:
            self._warmUpLocked()
            payload = self._getJson("/api/course/", params={
                "q": query, "page_size": max(1, min(int(page_size), 20)), "page": int(page),
            })
            return [_pickCourse(item) for item in (payload.get("items") or [])]

    def getCourseDetail(self, course_id: int) -> dict[str, Any]:
        """GET /api/course/<id> - course detail + offered_courses[]."""
        with self._lock:
            self._warmUpLocked()
            payload = self._getJson(f"/api/course/{int(course_id)}")
            result = _pickCourse(payload)
            result["offered_courses"] = payload.get("offered_courses") or []
            result["moderator_remark"] = payload.get("moderator_remark", "")
            return result

    def listReviews(
        self,
        course_id: int,
        order_by: str = "updated_at",
        page_size: int = 10,
        page: int = 1,
    ) -> dict[str, Any]:
        """GET /api/course/<id>/review - paginated review list."""
        with self._lock:
            self._warmUpLocked()
            payload = self._getJson(f"/api/course/{int(course_id)}/review", params={
                "order_by": order_by, "page_size": max(1, min(int(page_size), 20)), "page": int(page),
            })
            return {
                "items": [_pickReview(item) for item in (payload.get("items") or [])],
                "total": payload.get("total"),
                "page": payload.get("page"),
                "page_size": payload.get("page_size"),
            }

    def searchCourseFacets(self, query: str) -> dict[str, Any]:
        """GET /api/course/filter?q= - facet aggregation (credits/departments)."""
        with self._lock:
            self._warmUpLocked()
            return self._getJson("/api/course/filter", params={"q": query})

    def listHotCourses(self, page_size: int = 10) -> dict[str, Any]:
        """GET /api/course/hot?page_size= - weekly hot courses."""
        with self._lock:
            self._warmUpLocked()
            payload = self._getJson("/api/course/hot", params={
                "page_size": max(1, min(int(page_size), 20)),
            })
            items = []
            for entry in payload.get("items") or []:
                picked = _pickCourse(entry.get("course") or entry)
                for key in ("hot_count", "period", "rank"):
                    if key in entry:
                        picked[key] = entry[key]
                items.append(picked)
            return {
                "period": payload.get("period"),
                "period_key": payload.get("period_key"),
                "items": items,
            }

    def searchTeachers(self, query: str) -> dict[str, Any]:
        """GET /api/teacher/filter?q= - teacher search/facet aggregation."""
        with self._lock:
            self._warmUpLocked()
            return self._getJson("/api/teacher/filter", params={"q": query})

    # ── private helpers (assume self._lock is held) ─────────────────────

    def _warmUpLocked(self) -> None:
        if self._warmed:
            return
        try:
            self._client.get("/")
        except httpx.HTTPError:
            # Warm-up is best-effort; the cookie jar may be empty but the
            # API still works without WAF cookies in many cases. Do not
            # fail the call over it - the real error surfaces on the API.
            pass
        finally:
            self._warmed = True

    def _getJson(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            response = self._client.get(path, params=params)
        except httpx.TimeoutException as e:
            raise JCourseError("timeout", f"course.sjtu.plus timeout: {e}", status_code=None) from e
        except httpx.HTTPError as e:
            raise JCourseError("http_error", f"course.sjtu.plus request failed: {e}") from e

        if response.status_code in (401, 403):
            raise JCourseError(
                "invalid_token",
                "course.sjtu.plus API key is invalid or expired; open 设置→认证 and refresh the key",
                status_code=response.status_code,
            )
        try:
            payload = response.json()
        except json.JSONDecodeError:
            raise JCourseError(
                "invalid_json",
                f"course.sjtu.plus returned non-JSON (status {response.status_code})",
                status_code=response.status_code,
            )
        if response.status_code >= 400:
            error_text = payload.get("error") if isinstance(payload, dict) else None
            raise JCourseError(
                "http_error",
                error_text or f"course.sjtu.plus error (status {response.status_code})",
                status_code=response.status_code,
            )
        if not isinstance(payload, dict):
            raise JCourseError(
                "invalid_json",
                "course.sjtu.plus returned an unexpected payload shape",
                status_code=response.status_code,
            )
        return payload
