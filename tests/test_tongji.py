"""TJUclaw public course, Canvas-workbench, and web-research tests."""

from __future__ import annotations

import os
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import httpx  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from agent.integrations.tongji.TongjiCourseService import TongjiCourseService  # noqa: E402
from agent.integrations.web.WebClient import PublicWebClient, WebResearchError  # noqa: E402
from agent.integrations.web.WebTools import ReadWebPageTool, SearchWebTool  # noqa: E402
from gateway.TongjiRouter import createTongjiRouter  # noqa: E402


class TongjiCourseServiceTests(unittest.TestCase):
    def test_normalizes_public_course_api_and_returns_clear_boundaries(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.host, "jcourse.yourtj.de")
            self.assertEqual(request.url.params["q"], "计算机")
            return httpx.Response(200, json={"courses": [
                {"id": 9, "courseName": "计算机网络", "courseCode": "CS101", "teacher": "王老师", "rating": 4.7, "reviewCount": 12},
            ]})

        service = TongjiCourseService(transport=httpx.MockTransport(handler))
        result = service.search("计算机", 2026)
        self.assertEqual(result["recommendations"][0]["name"], "计算机网络")
        self.assertEqual(result["recommendations"][0]["code"], "CS101")
        self.assertIn("不会登录", " ".join(result["guidance"]))
        self.assertEqual(result["sources"]["community_url"], "https://xk.yourtj.de/")
        service.close()

    def test_source_failure_keeps_plan_links_available(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            offline = Path(temp) / "courses.json"
            offline.write_text(json.dumps({"courses": [
                {"id": 1, "name": "建筑设计基础", "code": "A1", "teacher": "张老师", "department": "建筑与城市规划学院", "categories": ["专业基础课"], "rating": {"count": 8, "avg": 4.6}},
                {"id": 2, "name": "建筑历史专题", "code": "A2", "teacher": "李老师", "department": "建筑与城市规划学院", "categories": ["专业选修课"], "rating": {"count": 3, "avg": 4.3}},
                {"id": 3, "name": "城市文化", "code": "G1", "teacher": "王老师", "department": "人文学院", "categories": ["人文经典与审美素养"], "rating": {"count": 4, "avg": 4.8}},
            ]}, ensure_ascii=False), encoding="utf-8")
            service = TongjiCourseService(
                transport=httpx.MockTransport(lambda request: httpx.Response(503)),
                offline_catalog_path=offline,
            )
            result = service.search("建筑", 2025)
            self.assertTrue(result["offline"])
            self.assertTrue(result["recommendations"])
            self.assertEqual(result["recommendations"][0]["data_source"], "offline_history")
            self.assertTrue(result["simulated_plan"])
            self.assertIn("不可用", result["source_note"])
            self.assertIn("directory_url", result["sources"])
            service.close()


class PublicWebClientTests(unittest.TestCase):
    def test_search_unwraps_duckduckgo_destination(self) -> None:
        html = '''<a class="result__a" href="//duckduckgo.com/l/?uddg=https%253A%252F%252Fexample.com%252Fnews">Example title</a><div class="result__snippet">Useful source</div>'''
        client = PublicWebClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, text=html)))
        result = client.search("example")
        self.assertEqual(result, [{"title": "Example title", "url": "https://example.com/news", "snippet": "Useful source"}])
        client.close()

    def test_read_rejects_local_url_and_tools_advertise_web_capability(self) -> None:
        client = PublicWebClient()
        with self.assertRaises(WebResearchError):
            client.readPage("http://127.0.0.1/private")
        self.assertEqual(SearchWebTool(client).definition.integration, "web")
        self.assertIn("web.read", SearchWebTool(client).definition.capabilities)
        self.assertEqual(ReadWebPageTool(client).definition.safetyLevel, "read_only")
        client.close()


class _CourseService:
    DIRECTORY_URL = "https://www.tongji.icu/"
    COMMUNITY_URL = "https://xk.yourtj.de/"

    def search(self, major: str, year: int, limit: int) -> dict:
        return {"major": major, "year": year, "recommendations": [], "sources": {"directory_url": self.DIRECTORY_URL, "community_url": self.COMMUNITY_URL}}


class _WebClient:
    def search(self, query: str, limit: int) -> list[dict[str, str]]:
        return [{"title": query, "url": "https://example.com", "snippet": "source"}]

    def readPage(self, url: str, max_chars: int) -> dict[str, str]:
        return {"url": url, "title": "Example", "text": "content"}


class _CanvasClient:
    def __init__(self, base_url: str, token: str) -> None:
        self.base_url, self.token = base_url, token

    def listCourses(self) -> list[dict]:
        return [{"id": 1, "name": "Studio", "html_url": "https://canvas.tongji.edu.cn/courses/1"}]

    def getTodo(self) -> list[dict]:
        return [{"assignment_id": 2, "name": "Sketch", "course_name": "Studio", "html_url": "https://canvas.tongji.edu.cn/a/2"}]

    def listAssignments(self, course_id: int) -> list[dict]:
        return [{"id": 2, "name": "Sketch", "due_at": "2026-09-01T12:00:00Z"}]

    def getAssignmentDetail(self, course_id: int, assignment_id: int) -> dict:
        return {"id": assignment_id, "course_id": course_id, "name": "Sketch", "description_text": "Draw a plan."}

    def close(self) -> None:
        pass


class TongjiRouterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._cwd = os.getcwd()
        self._tmp = tempfile.mkdtemp(prefix="tjuclaw_router_")
        os.chdir(self._tmp)
        app = FastAPI()
        app.include_router(createTongjiRouter(_CourseService(), _WebClient(), _CanvasClient))
        self.client = TestClient(app)

    def tearDown(self) -> None:
        os.chdir(self._cwd)
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_canvas_secret_is_never_returned_and_dashboard_uses_local_config(self) -> None:
        saved = self.client.put("/tongji/canvas/config", json={"base_url": "https://canvas.tongji.edu.cn/", "token": "secret-token"})
        self.assertEqual(saved.status_code, 200)
        self.assertNotIn("secret-token", saved.text)
        self.assertTrue(saved.json()["configured"])
        dashboard = self.client.get("/tongji/canvas/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertEqual(dashboard.json()["courses"][0]["name"], "Studio")
        courses = self.client.get("/tongji/canvas/courses")
        self.assertEqual(courses.status_code, 200)
        self.assertEqual(courses.json()["courses"][0]["id"], 1)
        assignments = self.client.get("/tongji/canvas/courses/1/assignments")
        self.assertEqual(assignments.status_code, 200)
        self.assertEqual(assignments.json()["assignments"][0]["id"], 2)
        detail = self.client.get("/tongji/canvas/courses/1/assignments/2")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["assignment"]["description_text"], "Draw a plan.")
        self.assertNotIn("secret-token", detail.text)

    def test_workbench_endpoints_validate_and_return_public_results(self) -> None:
        course = self.client.post("/tongji/course/plan", json={"major": "建筑", "year": 2024})
        self.assertEqual(course.status_code, 200)
        self.assertEqual(course.json()["major"], "建筑")
        web = self.client.post("/tongji/web/search", json={"query": "同济 选课"})
        self.assertEqual(web.status_code, 200)
        self.assertEqual(web.json()["results"][0]["url"], "https://example.com")
        bad = self.client.put("/tongji/canvas/config", json={"base_url": "http://localhost:8000", "token": "x"})
        self.assertEqual(bad.status_code, 400)
