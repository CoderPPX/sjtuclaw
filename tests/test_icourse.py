"""Tests for the icourse163 client (agent/integrations/sjtu/IcourseClient.py).

Covers:
  - warm-up before every RPC (first request is GET /), and the warm-up
    response re-issuing STUDY_INFO into the jar
  - csrfKey= equals the NTESSTUDYSI cookie
  - listCourses form data (type=30/p/psize/courseType) and totlePageCount
  - getCourseTermDetail learn-page Referer
  - warm-up without STUDY_INFO set-cookie -> session_expired
  - extractDeadlines pure-function cases (skip scored/expired/submitted,
    keep pending, legacy units contentType==5)

Runs with: python -m unittest tests.test_icourse -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import httpx  # noqa: E402

from agent.integrations.sjtu.IcourseClient import IcourseClient, IcourseError, extractDeadlines  # noqa: E402

_COOKIES = {
    "NTESSTUDYSI": "csrf-abc",
    "STUDY_INFO": "u1",
    "STUDY_SESS": "s1",
    "STUDY_PERSIST": "p1",
}

_CHAPTERS = [
    {
        "name": "第一章 函数与极限",
        "quizs": [
            {"name": "单元测验1", "test": {"userScore": 0, "testScore": 0,
                                           "deadline": 5000000000000, "usedTryCount": 0}},
            {"name": "已得分的测验", "test": {"userScore": 90, "testScore": 0,
                                             "deadline": 5000000000000, "usedTryCount": 0}},
            {"name": "已提交的测验", "test": {"userScore": 0, "testScore": 0,
                                             "deadline": 5000000000000, "usedTryCount": 2}},
            {"name": "已过期测验", "test": {"userScore": 0, "testScore": 0,
                                           "deadline": 1000000000, "usedTryCount": 0}},
        ],
        "lessons": [
            {"units": [
                {"name": "旧格式测验", "contentType": 5, "testScore": 0,
                 "deadline": 6000000000000},
                {"name": "非测验单元", "contentType": 1, "testScore": 0,
                 "deadline": 6000000000000},
            ]}
        ],
    }
]


def _transport(requests: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == "/":
            return httpx.Response(
                200,
                headers={"Set-Cookie": "STUDY_INFO=u2; Domain=.icourse163.org; Path=/"},
                text="<html>首页</html>",
            )
        if request.method == "POST" and "learnerCourseRpcBean" in request.url.path:
            return httpx.Response(200, json={
                "code": 0,
                "result": {
                    "result": [
                        {"id": 101, "name": "微积分(一)",
                         "termPanel": {"id": 2001},
                         "schoolPanel": {"shortName": "sjtu"}},
                    ],
                    "pagination": {"totlePageCount": 1},
                },
            })
        if request.method == "POST" and "courseBean" in request.url.path:
            return httpx.Response(200, json={
                "code": 0,
                "result": {"mocTermDto": {"chapters": _CHAPTERS}},
            })
        return httpx.Response(404, text="not found")

    return httpx.MockTransport(handler)


class IcourseClientTests(unittest.TestCase):
    def test_missing_cookies_raises(self) -> None:
        with self.assertRaises(IcourseError) as ctx:
            IcourseClient({"STUDY_INFO": "x"})
        self.assertEqual(ctx.exception.code, "missing_cookies")

    def test_warmup_first_then_rpc_with_csrf(self) -> None:
        requests: list[httpx.Request] = []
        client = IcourseClient(_COOKIES, transport=_transport(requests))
        result = client.listCourses(course_type=1, page=1)
        self.assertEqual(len(requests), 2)
        # warm-up is always the first request
        self.assertEqual(requests[0].method, "GET")
        self.assertEqual(requests[0].url.path, "/")
        rpc = requests[1]
        self.assertEqual(rpc.method, "POST")
        self.assertIn("learnerCourseRpcBean", rpc.url.path)
        self.assertEqual(rpc.url.params["csrfKey"], "csrf-abc")
        body = rpc.read().decode()
        self.assertIn("type=30", body)
        self.assertIn("p=1", body)
        self.assertIn("psize=20", body)
        self.assertIn("courseType=1", body)
        self.assertEqual(result["items"][0]["course_id"], 101)
        self.assertEqual(result["items"][0]["term_id"], 2001)
        self.assertEqual(result["items"][0]["school_short_name"], "sjtu")
        self.assertEqual(result["total_pages"], 1)
        client.close()

    def test_term_detail_referer(self) -> None:
        requests: list[httpx.Request] = []
        client = IcourseClient(_COOKIES, transport=_transport(requests))
        detail = client.getCourseTermDetail(101, 2001, "sjtu")
        rpc = requests[1]
        self.assertIn("courseBean", rpc.url.path)
        self.assertEqual(rpc.url.params["csrfKey"], "csrf-abc")
        self.assertIn("termId=2001", rpc.read().decode())
        self.assertIn(
            "https://www.icourse163.org/learn/sjtu-101?tid=2001",
            rpc.headers["Referer"],
        )
        self.assertEqual(len(detail["chapters"]), 1)
        client.close()

    def test_warmup_without_study_info_raises_session_expired(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="<html>no cookie</html>")

        client = IcourseClient(_COOKIES, transport=httpx.MockTransport(handler))
        with self.assertRaises(IcourseError) as ctx:
            client.listCourses()
        self.assertEqual(ctx.exception.code, "session_expired")
        self.assertIn("设置→认证", ctx.exception.message)
        client.close()

    def test_extract_deadlines_pure_function(self) -> None:
        # now = 4000000000000 ms: the 5e12 quiz/unit deadlines are pending,
        # the 1e9 deadline is expired.
        deadlines = extractDeadlines(101, 2001, _CHAPTERS, now_ms=4_000_000_000_000)
        self.assertEqual(len(deadlines), 2)  # quiz 单元测验1 + legacy unit 旧格式测验
        by_name = {d["name"]: d for d in deadlines}
        self.assertIn("单元测验1", by_name)
        self.assertIn("旧格式测验", by_name)
        self.assertEqual(by_name["单元测验1"]["kind"], "quiz")
        self.assertEqual(by_name["单元测验1"]["deadline_ts"], 5_000_000_000_000)
        self.assertTrue(by_name["单元测验1"]["deadline_iso"])  # non-empty ISO
        self.assertEqual(by_name["旧格式测验"]["kind"], "unit")
        # skipped: scored, submitted, expired, non-quiz unit
        self.assertNotIn("已得分的测验", by_name)
        self.assertNotIn("已提交的测验", by_name)
        self.assertNotIn("已过期测验", by_name)
        self.assertNotIn("非测验单元", by_name)

    def test_extract_deadlines_injectable_now(self) -> None:
        # With now far in the future, everything pending becomes expired.
        deadlines = extractDeadlines(101, 2001, _CHAPTERS, now_ms=9_999_999_999_999)
        self.assertEqual(deadlines, [])


if __name__ == "__main__":
    unittest.main()
