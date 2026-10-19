"""icourse163.org (中国大学MOOC) HTTP client - read-only.

Gray-area internal ``.rpc`` endpoints (no official API), reverse-engineered
from sjtu-agent v0.20.0. Auth is an independent 手机号+密码 account whose
session cookies (``NTESSTUDYSI`` + ``STUDY_*``) are captured once in the
desktop embedded browser (Settings->认证).

Two invariants make this work:
- **Warm-up before every protected RPC**: GET the homepage first so the
  server re-issues the domain-level ``STUDY_*`` cookies into the jar; without
  it the manually-loaded cookies are not carried and the RPCs return null.
- **Learn-page Referer** on the term-detail RPC (anti-bot); some accounts
  otherwise get ``result=null``.

Session validity is checked during warm-up: if the server does not re-issue
``STUDY_INFO``, the cookies are dead -> actionable ``session_expired`` error.

Concurrency: every public method serializes on an internal ``threading.Lock``
so warm-up -> RPC stays atomic across runs.
"""

from __future__ import annotations

import threading
import time
from typing import Any
import json

import httpx
from agent.providers.ProxyEnvironment import httpClientOptions

ICOURSE_BASE_URL = "https://www.icourse163.org"
_BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
_SESSION_EXPIRED_HINT = (
    "中国大学MOOC 会话已过期或无效,请打开 设置→认证 重新完成登录"
)


class IcourseError(Exception):
    """Raised for HTTP/session errors from icourse163."""

    def __init__(self, code: str, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def extractDeadlines(
    course_id: int,
    term_id: int,
    chapters: list[dict[str, Any]],
    now_ms: int | None = None,
) -> list[dict[str, Any]]:
    """Extract pending quiz/test deadlines from a course term's chapters.

    Pure function (no I/O): skips items that are already scored
    (``userScore``/``testScore`` > 0), already submitted (``usedTryCount`` > 0),
    or already past their deadline. Both the new ``quizs[].test`` shape and the
    legacy ``lessons[].units[]`` (``contentType == 5``) shape are handled.
    ``now_ms`` is injectable for deterministic tests.
    """
    now = now_ms if now_ms is not None else int(time.time() * 1000)
    deadlines: list[dict[str, Any]] = []

    def _expired(deadline: Any) -> bool:
        return isinstance(deadline, (int, float)) and deadline > 0 and int(deadline) < now

    for chapter in chapters:
        chapter_name = chapter.get("name") or chapter.get("chapterName") or ""
        for quiz in chapter.get("quizs") or []:
            test = quiz.get("test") or {}
            if not test:
                continue
            deadline = test.get("deadline")
            already_scored = (test.get("userScore") or 0) > 0 or (test.get("testScore") or 0) > 0
            already_submitted = (test.get("usedTryCount") or 0) > 0
            if already_scored or already_submitted or _expired(deadline):
                continue
            deadlines.append({
                "course_id": int(course_id), "term_id": int(term_id),
                "chapter": chapter_name,
                "name": quiz.get("name") or quiz.get("quizName") or "",
                "deadline_ts": deadline,
                "deadline_iso": _msToIso(deadline),
                "used_try_count": test.get("usedTryCount", 0),
                "kind": "quiz",
            })
        for lesson in chapter.get("lessons") or []:
            for unit in lesson.get("units") or []:
                if unit.get("contentType") != 5:
                    continue
                deadline = unit.get("deadline") or unit.get("testEndTime")
                already_scored = (unit.get("testScore") or 0) > 0
                if already_scored or _expired(deadline):
                    continue
                deadlines.append({
                    "course_id": int(course_id), "term_id": int(term_id),
                    "chapter": chapter_name,
                    "name": unit.get("name") or unit.get("unitName") or "",
                    "deadline_ts": deadline,
                    "deadline_iso": _msToIso(deadline),
                    "used_try_count": unit.get("usedTryCount", 0),
                    "kind": "unit",
                })
    return deadlines


def _msToIso(deadline: Any) -> str | None:
    if not isinstance(deadline, (int, float)) or deadline <= 0:
        return None
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(int(deadline) / 1000))


class IcourseClient:
    """Read-only client for the icourse163 MOOC RPC endpoints."""

    def __init__(
        self,
        cookies: dict[str, str],
        timeout: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not cookies.get("NTESSTUDYSI"):
            raise IcourseError(
                "missing_cookies",
                "中国大学MOOC 未配置会话;请打开 设置→认证 完成登录",
            )
        self._cookies = dict(cookies)
        self._lock = threading.Lock()
        self._client = httpx.Client(
            **httpClientOptions(transport=transport),
            base_url=ICOURSE_BASE_URL,
            cookies=cookies,
            headers={"User-Agent": _BROWSER_UA},
            follow_redirects=True,
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        """Close the underlying HTTP client."""
        with self._lock:
            self._client.close()

    def csrfKey(self) -> str:
        """The NTESSTUDYSI value used as the csrfKey query parameter."""
        return self._cookies["NTESSTUDYSI"]

    # ── public API (each serializes on the lock) ────────────────────────

    def warmUp(self) -> bool:
        """GET the homepage so the server re-issues domain cookies.

        Returns True if STUDY_INFO was re-issued (session alive). Raises
        ``session_expired`` when the cookies are dead.
        """
        with self._lock:
            return self._warmUpLocked()

    def listCourses(
        self, course_type: int = 1, page: int = 1, page_size: int = 20
    ) -> dict[str, Any]:
        """POST learnerCourseRpcBean.getMyLearnedCoursePanelList.rpc."""
        with self._lock:
            self._warmUpLocked()
            payload = self._postRpc(
                "learnerCourseRpcBean.getMyLearnedCoursePanelList.rpc",
                data={"type": 30, "p": int(page), "psize": int(page_size), "courseType": int(course_type)},
            )
            result = payload.get("result") or {}
            items = []
            for entry in result.get("result") or []:
                term = entry.get("termPanel") or {}
                school = entry.get("schoolPanel") or {}
                items.append({
                    "course_id": entry.get("id"),
                    "name": entry.get("name"),
                    "term_id": term.get("id"),
                    "school_short_name": school.get("shortName"),
                })
            pagination = result.get("pagination") or {}
            return {
                "items": items,
                "total_pages": pagination.get("totlePageCount"),
            }

    def getCourseTermDetail(
        self, course_id: int, term_id: int, school_short_name: str
    ) -> dict[str, Any]:
        """POST courseBean.getLastLearnedMocTermDto.rpc (learn-page Referer required)."""
        with self._lock:
            self._warmUpLocked()
            payload = self._postRpc(
                "courseBean.getLastLearnedMocTermDto.rpc",
                data={"termId": int(term_id)},
                headers={
                    "Referer": (
                        f"{ICOURSE_BASE_URL}/learn/{school_short_name}-{int(course_id)}"
                        f"?tid={int(term_id)}"
                    )
                },
            )
            result = payload.get("result") or {}
            moc_term = result.get("mocTermDto") or {}
            return {
                "course_id": int(course_id),
                "term_id": int(term_id),
                "chapters": list(moc_term.get("chapters") or []),
            }

    # ── private helpers (assume self._lock is held) ─────────────────────

    def _warmUpLocked(self) -> bool:
        try:
            response = self._client.get("/")
        except httpx.TimeoutException as e:
            raise IcourseError("timeout", f"中国大学MOOC 请求超时: {e}") from e
        except httpx.HTTPError as e:
            raise IcourseError("http_error", f"中国大学MOOC 请求失败: {e}") from e
        if "STUDY_INFO" not in response.headers.get("set-cookie", ""):
            raise IcourseError("session_expired", _SESSION_EXPIRED_HINT, status_code=response.status_code)
        return True

    def _postRpc(
        self,
        method: str,
        *,
        data: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        url = f"/web/j/{method}"
        try:
            response = self._client.post(
                url,
                params={"csrfKey": self._cookies["NTESSTUDYSI"]},
                data=data,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Referer": ICOURSE_BASE_URL + "/",
                    **(headers or {}),
                },
            )
        except httpx.TimeoutException as e:
            raise IcourseError("timeout", f"中国大学MOOC 请求超时: {e}") from e
        except httpx.HTTPError as e:
            raise IcourseError("http_error", f"中国大学MOOC 请求失败: {e}") from e
        if response.status_code >= 400:
            raise IcourseError(
                "http_error",
                f"中国大学MOOC 错误 (status {response.status_code})",
                status_code=response.status_code,
            )
        try:
            payload = response.json()
        except json.JSONDecodeError:
            raise IcourseError(
                "invalid_json",
                "中国大学MOOC 返回非 JSON",
                status_code=response.status_code,
            )
        if not isinstance(payload, dict) or payload.get("result") is None:
            # The RPCs return result=null on invalid/anti-bot-protected calls.
            raise IcourseError(
                "invalid_session",
                "中国大学MOOC 返回空结果(可能会话失效或缺少 learn 页 Referer)",
                status_code=response.status_code,
            )
        return payload


def probeIcourseSession(cookies: dict[str, str]) -> bool:
    """Validate stored/captured cookies using the normal warm-up contract."""
    client: IcourseClient | None = None
    try:
        client = IcourseClient(cookies)
        return client.warmUp()
    except IcourseError:
        return False
    finally:
        if client is not None:
            client.close()
