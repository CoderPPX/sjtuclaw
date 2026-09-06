"""Tests for the course.sjtu.plus client (agent/integrations/sjtu/JCourseClient.py).

Covers:
  - lazy WAF warm-up: first request is GET /, later API requests carry the
    Set-Cookie acw_tc from the warm-up response
  - Authorization: Bearer jc_... header on every API request
  - search params (q/page_size/page) and compact item shape
  - reviews: score is a string, vote counts picked
  - 404 {"error":"..."} -> http_error; 401 -> invalid_token
  - missing/placeholder key -> JCourseError("missing_key") at construction
  - concurrent calls from multiple threads are serialized by the client lock

Runs with: python -m unittest tests.test_jcourse -v
"""

from __future__ import annotations

import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import httpx  # noqa: E402

from agent.integrations.sjtu.JCourseClient import JCourseClient, JCourseError  # noqa: E402

_SEARCH_ITEM = {
    "id": 12058, "code": "MATH1201", "name": "高等数学I", "credit": 6,
    "department": "数学科学学院", "language": "中文", "target_years": ["2025"],
    "categories": None, "last_semester": "2025-2026-1",
    "main_teacher": {"id": 5435, "code": "08930", "name": "陈春丽",
                     "department": "数学科学学院", "title": "副教授"},
    "rating": {"count": 196, "avg": 4.97, "score": 4.94,
               "distribution": [0, 0, 0, 0, 196]},
}


def _wafTransport(requests: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        path = request.url.path
        if path == "/":
            return httpx.Response(
                200, headers={"Set-Cookie": "acw_tc=waf1; Path=/"}, json={}
            )
        if path == "/api/course/":
            return httpx.Response(200, json={"items": [_SEARCH_ITEM]})
        if path == "/api/auth/me":
            return httpx.Response(
                200, json={"id": 32463, "username": "hash", "email": "", "role": "user"}
            )
        if path.endswith("/review"):
            return httpx.Response(200, json={
                "items": [{
                    "id": 65223, "course_id": 12058, "semester": "2025-2026-1",
                    "score": "95", "rating": 5, "content": "很好",
                    "moderator_remark": "", "vote": {"like_count": 0, "dislike_count": 5},
                    "created_at": "2026-08-12T16:42:48+08:00",
                    "updated_at": "2026-08-12T17:00:22+08:00",
                }],
                "total": 196, "page": 1, "page_size": 10,
            })
        if path == "/api/course/filter":
            return httpx.Response(200, json={
                "credits": [{"name": "3", "count": 4155}],
                "departments": [{"name": "数学科学学院", "count": 12}],
            })
        if path == "/api/course/hot":
            return httpx.Response(200, json={
                "period": "week", "period_key": "2026-34",
                "items": [{"course": _SEARCH_ITEM, "hot_count": 99}],
            })
        if path == "/api/teacher/filter":
            return httpx.Response(200, json={"departments": []})
        if "/api/course/" in path:
            if request.url.path == "/api/course/999":
                return httpx.Response(404, json={"error": "课程不存在"})
            return httpx.Response(200, json={**_SEARCH_ITEM, "offered_courses": []})
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler)


class JCourseClientTests(unittest.TestCase):
    def test_missing_key_raises_at_construction(self) -> None:
        with self.assertRaises(JCourseError) as ctx:
            JCourseClient("")
        self.assertEqual(ctx.exception.code, "missing_key")
        with self.assertRaises(JCourseError):
            JCourseClient("YOUR_JC_API_KEY")

    def test_protocol_less_base_url_raises_clear_error(self) -> None:
        """Swapped/omitted scheme must not surface as a cryptic httpx error."""
        with self.assertRaises(JCourseError) as ctx:
            JCourseClient("jc_test", "jc_1d0d38078c401")  # base_url got an API key
        self.assertEqual(ctx.exception.code, "invalid_base_url")
        self.assertIn("http", ctx.exception.message)
        with self.assertRaises(JCourseError):
            JCourseClient("jc_test", "course.sjtu.plus")

    def test_warmup_then_bearer_and_waf_cookie(self) -> None:
        requests: list[httpx.Request] = []
        client = JCourseClient("jc_test", transport=_wafTransport(requests))
        client.searchCourses("数学", page_size=3, page=1)
        client.close()
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0].url.path, "/")  # warm-up first
        self.assertEqual(requests[1].url.path, "/api/course/")
        self.assertEqual(requests[1].headers["Authorization"], "Bearer jc_test")
        self.assertIn("acw_tc=waf1", requests[1].headers.get("cookie", ""))

    def test_search_params_and_shape(self) -> None:
        requests: list[httpx.Request] = []
        client = JCourseClient("jc_test", transport=_wafTransport(requests))
        items = client.searchCourses("数学", page_size=3, page=1)
        self.assertEqual(requests[1].url.params["q"], "数学")
        self.assertEqual(requests[1].url.params["page_size"], "3")
        self.assertEqual(requests[1].url.params["page"], "1")
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item["code"], "MATH1201")
        self.assertEqual(item["main_teacher"]["title"], "副教授")
        self.assertEqual(item["rating"]["distribution"], [0, 0, 0, 0, 196])
        client.close()

    def test_page_size_clamped_to_20(self) -> None:
        requests: list[httpx.Request] = []
        client = JCourseClient("jc_test", transport=_wafTransport(requests))
        client.searchCourses("x", page_size=999)
        self.assertEqual(requests[1].url.params["page_size"], "20")
        client.close()

    def test_review_score_is_string(self) -> None:
        requests: list[httpx.Request] = []
        client = JCourseClient("jc_test", transport=_wafTransport(requests))
        result = client.listReviews(12058)
        review = result["items"][0]
        self.assertIsInstance(review["score"], str)
        self.assertEqual(review["score"], "95")
        self.assertEqual(review["vote"], {"like_count": 0, "dislike_count": 5})
        self.assertEqual(result["total"], 196)
        client.close()

    def test_course_detail_picks_offered_courses(self) -> None:
        requests: list[httpx.Request] = []
        client = JCourseClient("jc_test", transport=_wafTransport(requests))
        detail = client.getCourseDetail(12058)
        self.assertEqual(detail["code"], "MATH1201")
        self.assertIn("offered_courses", detail)
        client.close()

    def test_not_found_maps_to_http_error(self) -> None:
        requests: list[httpx.Request] = []
        client = JCourseClient("jc_test", transport=_wafTransport(requests))
        with self.assertRaises(JCourseError) as ctx:
            client.getCourseDetail(999)
        self.assertEqual(ctx.exception.code, "http_error")
        self.assertEqual(ctx.exception.message, "课程不存在")
        client.close()

    def test_unauthorized_maps_to_invalid_token(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/":
                return httpx.Response(200, json={})
            return httpx.Response(401, json={"error": "unauthorized"})

        client = JCourseClient("jc_bad", transport=httpx.MockTransport(handler))
        with self.assertRaises(JCourseError) as ctx:
            client.searchCourses("x")
        self.assertEqual(ctx.exception.code, "invalid_token")
        self.assertIn("设置→认证", ctx.exception.message)
        client.close()

    def test_concurrent_calls_serialized(self) -> None:
        requests: list[httpx.Request] = []
        client = JCourseClient("jc_test", transport=_wafTransport(requests))

        def work(_: int) -> list:
            return client.searchCourses("数学", page_size=1, page=1)

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(work, range(16)))
        client.close()
        self.assertEqual(len(results), 16)
        for items in results:
            self.assertEqual(len(items), 1)
        # 16 API calls + warm-up GET once = 17 requests; warm-up happened once.
        self.assertEqual(len(requests), 17)
        warmups = [r for r in requests if r.url.path == "/"]
        self.assertEqual(len(warmups), 1)


if __name__ == "__main__":
    unittest.main()
