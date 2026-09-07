"""Tests for the 教务系统 client (agent/integrations/sjtu/JwxtClient.py).

Covers:
  - timetable: POST /kbcx/xskbcx_cxXsKb.html, form body xnm/xqm, Referer, kbList parse
  - grades two-step: hidden-field harvest (both attribute orders) -> jqGrid POST
  - session expiry: "jAccount" marker in any response -> session_expired
  - SEMESTER_CODES mapping (1->3, 2->12, summer->16)

Runs with: python -m unittest tests.test_jwxt -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import httpx  # noqa: E402

from agent.integrations.sjtu.JwxtClient import (  # noqa: E402
    JwxtClient,
    JwxtError,
    SEMESTER_CODES,
    extractHiddenFields,
    probeJwxtSession,
)

_GRADES_PAGE = """
<html><body>
<form>
  <input type="hidden" name="xsh" value="011"/>
  <input type="hidden" value="2025-2026" name="xnm"/>
  <input name="yhm" type="hidden" value="stu001"/>
  <input type="text" name="ignored" value="no"/>
</form>
</body></html>
"""


def _transport(requests: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/kbcx/xskbcx_cxXsKb.html":
            return httpx.Response(200, json={
                "kbList": [
                    {"kcmc": "高等数学I", "kch": "MATH1201", "xm": "陈春丽",
                     "cdmc": "上院-100", "xqmc": "闵行", "xqj": 1, "jcs": "1-2",
                     "zcd": "1-16周"},
                ]
            })
        if request.url.path == "/cjcx/cjcx_cxDgXscj.html":
            return httpx.Response(200, text=_GRADES_PAGE)
        if request.url.path == "/cjcx/cjcx_cxXsgrcj.html":
            return httpx.Response(200, json={
                "items": [{"xnm": "2025", "xqmmc": "第一学期", "kch": "MATH1201",
                           "kcmc": "高等数学I", "cj": "95", "jd": "4.3",
                           "xf": 6, "kcbj": "必修", "khfsmc": "考试"}]
            })
        if request.url.path == "/jaccountlogin":
            return httpx.Response(200, text='<html>正在跳转到 jAccount ...</html>')
        return httpx.Response(404, text="not found")

    return httpx.MockTransport(handler)


class JwxtClientTests(unittest.TestCase):
    def test_semester_codes(self) -> None:
        self.assertEqual(SEMESTER_CODES, {"1": 3, "2": 12, "summer": 16})

    def test_missing_cookies_raises(self) -> None:
        with self.assertRaises(JwxtError) as ctx:
            JwxtClient({})
        self.assertEqual(ctx.exception.code, "missing_cookies")

    def test_extract_hidden_fields_both_attribute_orders(self) -> None:
        fields = extractHiddenFields(_GRADES_PAGE)
        self.assertEqual(fields["xsh"], "011")   # name then value
        self.assertEqual(fields["xnm"], "2025-2026")  # value then name
        self.assertEqual(fields["yhm"], "stu001")
        self.assertNotIn("ignored", fields)      # type=text skipped

    def test_timetable_post_and_parse(self) -> None:
        requests: list[httpx.Request] = []
        client = JwxtClient({"JSESSIONID": "s1"}, transport=_transport(requests))
        rows = client.getTimetable(2025, 3)
        req = requests[0]
        self.assertEqual(req.method, "POST")
        self.assertEqual(req.url.path, "/kbcx/xskbcx_cxXsKb.html")
        self.assertEqual(req.read().decode(), "xnm=2025&xqm=3")
        self.assertIn("Referer", req.headers)
        self.assertEqual(rows[0]["kcmc"], "高等数学I")
        self.assertEqual(rows[0]["jcs"], "1-2")
        client.close()

    def test_grades_two_step(self) -> None:
        requests: list[httpx.Request] = []
        client = JwxtClient({"JSESSIONID": "s1"}, transport=_transport(requests))
        rows = client.getGrades(2025, 3)
        self.assertEqual(len(requests), 2)
        # Step 1: GET the grade page
        self.assertEqual(requests[0].method, "GET")
        self.assertEqual(requests[0].url.path, "/cjcx/cjcx_cxDgXscj.html")
        self.assertEqual(requests[0].url.params["gnmkdm"], "N305005")
        # Step 2: jqGrid POST with hidden fields + headers
        req = requests[1]
        self.assertEqual(req.method, "POST")
        self.assertEqual(req.url.path, "/cjcx/cjcx_cxXsgrcj.html")
        self.assertEqual(req.url.params["doType"], "query")
        self.assertEqual(req.headers["X-Requested-With"], "XMLHttpRequest")
        body = req.read().decode()
        self.assertIn("xsh=011", body)
        self.assertIn("xnm=2025", body)
        self.assertIn("xqm=3", body)
        self.assertIn("rows=500", body)
        self.assertIn("zd_fzdm=N305005-xs", body)
        self.assertEqual(rows[0]["cj"], "95")
        client.close()

    def test_session_expired_detected_in_timetable(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text='<html>jAccount 登录</html>')

        client = JwxtClient({"JSESSIONID": "s1"}, transport=httpx.MockTransport(handler))
        with self.assertRaises(JwxtError) as ctx:
            client.getTimetable(2025, 3)
        self.assertEqual(ctx.exception.code, "session_expired")
        self.assertIn("设置→认证", ctx.exception.message)
        client.close()

    def test_session_expired_detected_in_grades(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/cjcx/cjcx_cxDgXscj.html":
                return httpx.Response(200, text='<html>jAccount 登录</html>')
            return httpx.Response(200, json={})

        client = JwxtClient({"JSESSIONID": "s1"}, transport=httpx.MockTransport(handler))
        with self.assertRaises(JwxtError) as ctx:
            client.getGrades(2025, 3)
        self.assertEqual(ctx.exception.code, "session_expired")
        client.close()


class ProbeJwxtSessionTests(unittest.TestCase):
    """probeJwxtSession discriminates logged-in vs pre-auth by the SSO bounce."""

    def _probe(self, handler, **kwargs) -> bool:
        return probeJwxtSession(
            kwargs.pop("cookies", {"JSESSIONID": "s1"}),
            transport=httpx.MockTransport(handler),
            **kwargs,
        )

    def test_empty_cookies_false_without_request(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
            raise AssertionError("no request expected")

        self.assertFalse(self._probe(handler, cookies={}))

    def test_logged_in_portal_true(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(200, text="<html>我的 portal</html>")

        self.assertTrue(self._probe(handler))
        # Browser UA + cookies must be sent so the WAF/session behave as in
        # the embedded browser.
        self.assertIn("Chrome", seen[0].headers.get("User-Agent", ""))
        self.assertIn("JSESSIONID=s1", seen[0].headers.get("Cookie", ""))

    def test_pre_auth_bounce_to_login_page_false(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/":
                return httpx.Response(
                    302, headers={"Location": "/xtgl/login_slogin.html"}
                )
            return httpx.Response(200, text="<html>jAccount 登录</html>")

        self.assertFalse(self._probe(handler))

    def test_http_error_false(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(503, text="down")

        self.assertFalse(self._probe(handler))

    def test_network_error_false(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectTimeout("down", request=request)

        self.assertFalse(self._probe(handler))


if __name__ == "__main__":
    unittest.main()
