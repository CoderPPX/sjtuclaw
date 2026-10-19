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
from agent.providers.ProxyEnvironment import httpClientOptions

DEFAULT_JWXT_BASE_URL = "https://i.sjtu.edu.cn"
_BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
_SESSION_EXPIRED_HINT = (
    "教务系统会话已过期或无效,请打开 设置→认证 重新完成 jAccount 登录"
)

#: Semester (xqm) codes: first=3, second=12, summer=16.
SEMESTER_CODES = {"fall": 3, "spring": 12, "summer": 16}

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
            **httpClientOptions(transport=transport),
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
            payload = self._jsonObject(response)
            return self._recordList(payload, "kbList")

    def getGrades(self, xnm: int, xqm: int) -> list[dict[str, Any]]:
        """Two-step jqGrid query: fetch hidden fields, then POST the query."""
        with self._lock:
            # Step 1: load the grade page and harvest hidden identity fields
            # (they carry session-bound user context and must be re-fetched
            # on every call - never cached).
            step1_path = "/cjcx/cjcx_cxDgXscj.html"
            try:
                step1 = self._client.get(
                    step1_path, params={"gnmkdm": "N305005"},
                    headers={"Referer": f"{self._base_url}/"},
                )
            except httpx.TimeoutException as error:
                raise JwxtError("timeout", "教务系统请求超时") from error
            except httpx.HTTPError as error:
                raise JwxtError("http_error", "教务系统请求失败") from error
            self._checkSession(step1)
            hidden = extractHiddenFields(step1.text)

            # ZF's grid uses queryModel.* form fields, not jqGrid's page/rows.
            # Keep identity fields local to this request; never include them in
            # tool results or error messages.
            records: list[dict[str, Any]] = []
            seen_pages: set[str] = set()
            seen_keys: set[str] = set()
            expected_total: int | None = None
            for page in range(1, 101):
                params: dict[str, Any] = {
                    **hidden,
                    "xnm": str(xnm), "xqm": str(xqm),
                    "queryModel.currentPage": page,
                    "queryModel.showCount": 100,
                    "queryModel.sortName": "xnm",
                    "queryModel.sortOrder": "desc",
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
                payload = self._jsonObject(response)
                batch = self._recordList(payload, "items")
                total = self._gradeTotal(payload)
                if total is not None:
                    if expected_total is not None and total != expected_total:
                        raise JwxtError("incomplete_grades", "成绩总数在分页期间发生变化,请重新查询")
                    expected_total = total
                if not batch:
                    if expected_total is not None and len(records) != expected_total:
                        raise JwxtError("incomplete_grades", "成绩分页提前结束,未能取得全部记录")
                    return records
                # Ignore per-page framework fields when detecting an ignored
                # page parameter. Do not deduplicate course codes: retakes
                # and multiple teaching classes are distinct grade records.
                ignored = {"row_id", "queryModel", "userModel", "pageTotal",
                           "pageable", "rangeable", "listnav", "localeKey", "totalResult"}
                fingerprint = json.dumps(
                    [{k: v for k, v in row.items() if k not in ignored} for row in batch],
                    sort_keys=True, ensure_ascii=False,
                )
                if fingerprint in seen_pages:
                    raise JwxtError("incomplete_grades", "成绩接口重复返回同一页,无法确认完整性")
                seen_pages.add(fingerprint)
                for row in batch:
                    key = row.get("key")
                    if isinstance(key, str) and key:
                        if key in seen_keys:
                            raise JwxtError("incomplete_grades", "成绩分页出现重复记录,无法确认完整性")
                        seen_keys.add(key)
                records.extend(batch)
                if expected_total is not None:
                    if len(records) > expected_total:
                        raise JwxtError("incomplete_grades", "成绩返回条数与总数不一致")
                    if len(records) == expected_total:
                        return records
            raise JwxtError("incomplete_grades", "成绩分页超过安全上限,未能确认全部记录")

    # ── private helpers (assume self._lock is held) ─────────────────────

    @staticmethod
    def _jsonObject(response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except (ValueError, UnicodeError) as error:
            raise JwxtError("invalid_json", "教务接口返回非 JSON") from error
        if not isinstance(payload, dict):
            raise JwxtError("invalid_response", "教务接口响应结构异常")
        return payload

    @staticmethod
    def _recordList(payload: dict[str, Any], field: str) -> list[dict[str, Any]]:
        records = payload.get(field)
        if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
            raise JwxtError("invalid_response", "教务接口缺少有效的记录列表")
        return records

    @staticmethod
    def _gradeTotal(payload: dict[str, Any]) -> int | None:
        query = payload.get("queryModel")
        sources = [payload, query] if isinstance(query, dict) else [payload]
        totals: list[int] = []
        for source in sources:
            for field in ("totalResult", "records"):
                value = source.get(field)
                if value is None or value == "":
                    continue
                if isinstance(value, bool) or not str(value).isdigit():
                    raise JwxtError("invalid_response", "成绩分页总数格式异常")
                totals.append(int(value))
        if len(set(totals)) > 1:
            raise JwxtError("invalid_response", "成绩分页总数不一致")
        return totals[0] if totals else None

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
            raise JwxtError("timeout", "教务系统请求超时") from e
        except httpx.HTTPError as e:
            raise JwxtError("http_error", "教务系统请求失败") from e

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
            **httpClientOptions(transport=transport),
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
