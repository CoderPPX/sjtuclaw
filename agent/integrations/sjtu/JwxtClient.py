"""i.sjtu.edu.cn (教学信息服务网 / 教务系统) HTTP client - read-only.

Gray-area internal AJAX endpoints (no official API), reverse-engineered from
sjtu-agent v0.20.0. Auth is a jAccount SSO session: cookies captured once in
the desktop embedded browser (Settings->认证), then replayed by this client
with pure HTTP (browser UA + Referer).

Session expiry is detected by the ``jAccount`` marker appearing in any
response body (the SSO bounce landing page); that raises an actionable
``session_expired`` error instead of failing silently.

Concurrency: every public method serializes on an internal ``threading.Lock``
so shared-client access across runs never interleaves the multi-step flows.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Any
import json

import httpx

DEFAULT_JWXT_BASE_URL = "https://i.sjtu.edu.cn"
_BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
_SESSION_EXPIRED_HINT = (
    "教务系统会话已过期或无效,请打开 设置→认证 重新完成 jAccount 登录"
)

#: Semester (xqm) codes: first=3, second=12, summer=16.
SEMESTER_CODES = {"1": 3, "2": 12, "summer": 16}

_HIDDEN_INPUT_RE = re.compile(r"<input\b[^>]*>", re.IGNORECASE)
_NAME_RE = re.compile(r"name\s*=\s*[\"']([^\"']+)[\"']", re.IGNORECASE)
_VALUE_RE = re.compile(r"value\s*=\s*[\"']([^\"']*)[\"']", re.IGNORECASE)
_TYPE_HIDDEN_RE = re.compile(r"type\s*=\s*[\"']hidden[\"']", re.IGNORECASE)


class JwxtError(Exception):
    """Raised for HTTP/session errors from the 教务系统."""

    def __init__(self, code: str, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def extractHiddenFields(html: str) -> dict[str, str]:
    """Extract hidden form inputs from a zfsoft page, tolerant of both
    name-then-value and value-then-name attribute orders."""
    fields: dict[str, str] = {}
    for tag in _HIDDEN_INPUT_RE.findall(html):
        # Only explicit hidden inputs (per the documented two-step flow).
        if not _TYPE_HIDDEN_RE.search(tag):
            continue
        name_match = _NAME_RE.search(tag)
        if not name_match:
            continue
        value_match = _VALUE_RE.search(tag)
        fields[name_match.group(1)] = value_match.group(1) if value_match else ""
    return fields


class JwxtClient:
    """Read-only client for the 教务系统 timetable/grades AJAX endpoints."""

    def __init__(
        self,
        cookies: dict[str, str],
        base_url: str = DEFAULT_JWXT_BASE_URL,
        timeout: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not cookies:
            raise JwxtError(
                "missing_cookies",
                "教务系统未配置会话;请打开 设置→认证 完成 jAccount 登录",
            )
        self._base_url = base_url.rstrip("/")
        self._lock = threading.Lock()
        self._client = httpx.Client(
            base_url=self._base_url,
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

    # ── public API (each serializes on the lock) ────────────────────────

    def getTimetable(self, xnm: int, xqm: int) -> list[dict[str, Any]]:
        """POST /kbcx/xskbcx_cxXsKb.html - weekly timetable for a term."""
        with self._lock:
            response = self._postForm(
                "/kbcx/xskbcx_cxXsKb.html",
                data={"xnm": str(xnm), "xqm": str(xqm)},
                headers={"Referer": f"{self._base_url}/"},
            )
            self._checkSession(response)
            try:
                payload = response.json()
            except json.JSONDecodeError:
                raise JwxtError(
                    "invalid_json",
                    "教务课表接口返回非 JSON",
                    status_code=response.status_code,
                )
            return list(payload.get("kbList") or [])

    def getGrades(self, xnm: int, xqm: int) -> list[dict[str, Any]]:
        """Two-step jqGrid query: fetch hidden fields, then POST the query."""
        with self._lock:
            # Step 1: load the grade page and harvest hidden identity fields
            # (they carry session-bound user context and must be re-fetched
            # on every call - never cached).
            step1_path = "/cjcx/cjcx_cxDgXscj.html"
            step1 = self._client.get(
                step1_path, params={"gnmkdm": "N305005"},
                headers={"Referer": f"{self._base_url}/"},
            )
            self._checkSession(step1)
            hidden = extractHiddenFields(step1.text)

            # Step 2: POST the jqGrid query with hidden fields + paging.
            params: dict[str, Any] = {
                **hidden,
                "xnm": str(xnm), "xqm": str(xqm),
                "page": 1, "rows": 500, "sidx": "xnm", "sord": "desc",
                "_search": False, "nd": int(time.time() * 1000),
                "zd_fzdm": "N305005-xs", "kcbjdm": "",
            }
            response = self._postForm(
                "/cjcx/cjcx_cxXsgrcj.html",
                params={"doType": "query", "gnmkdm": "N305005"},
                data=params,
                headers={
                    "X-Requested-With": "XMLHttpRequest",
                    "Referer": f"{self._base_url}{step1_path}?gnmkdm=N305005",
                },
            )
            self._checkSession(response)
            try:
                payload = response.json()
            except json.JSONDecodeError:
                raise JwxtError(
                    "invalid_json",
                    "教务成绩接口返回非 JSON",
                    status_code=response.status_code,
                )
            return list(payload.get("items") or [])

    # ── private helpers (assume self._lock is held) ─────────────────────

    def _postForm(
        self,
        path: str,
        *,
        data: dict[str, Any],
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        try:
            return self._client.post(
                path, params=params, data=data,
                headers={"Content-Type": "application/x-www-form-urlencoded", **(headers or {})},
            )
        except httpx.TimeoutException as e:
            raise JwxtError("timeout", f"教务系统请求超时: {e}") from e
        except httpx.HTTPError as e:
            raise JwxtError("http_error", f"教务系统请求失败: {e}") from e

    def _checkSession(self, response: httpx.Response) -> None:
        """Raise session_expired when the SSO bounce landing page shows up."""
        if "jAccount" in response.text:
            raise JwxtError(
                "session_expired",
                _SESSION_EXPIRED_HINT,
                status_code=response.status_code,
            )
        if response.status_code >= 400:
            raise JwxtError(
                "http_error",
                f"教务系统错误 (status {response.status_code})",
                status_code=response.status_code,
            )


def probeJwxtSession(
    cookies: dict[str, str],
    *,
    base_url: str = DEFAULT_JWXT_BASE_URL,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> bool:
    """Return True when the cookies carry a live (logged-in) jwxt session.

    Discriminator: an unauthenticated GET ``/`` bounces to the local login
    page (``xtgl/login_slogin.html``), while a logged-in session stays on the
    portal. Cookie shape cannot tell the two apart (the domain only ever sets
    ``keepalive`` + ``JSESSIONID``), so the server must be asked.
    """
    if not cookies:
        return False
    try:
        with httpx.Client(
            base_url=base_url.rstrip("/"),
            cookies=cookies,
            headers={"User-Agent": _BROWSER_UA},
            follow_redirects=True,
            timeout=timeout,
            transport=transport,
        ) as client:
            response = client.get("/")
    except httpx.HTTPError:
        return False
    if response.status_code >= 400:
        return False
    landing = str(response.url)
    if "login_slogin" in landing or "login_slogin" in response.text:
        return False
    return True
