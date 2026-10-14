"""Tests for the Canvas LMS integration (agent/canvas/).

Covers:
  - CanvasConfig load (missing/valid/hasToken)
  - CanvasClient via httpx.MockTransport: list_courses pagination (Link rel=next),
    401 -> CanvasError("invalid_token"), list_assignments, get_file, download_file
  - CanvasTools: ListCoursesTool.execute -> ToolResult; DownloadFileTool lands in
    the workspace sandbox and rejects traversal.

Runs with: python -m unittest tests.test_canvas -v
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import httpx  # noqa: E402

from agent.integrations.canvas.CanvasConfig import CanvasConfig, loadCanvasConfig  # noqa: E402
from agent.integrations.canvas.CanvasClient import CanvasClient, CanvasError  # noqa: E402
from agent.providers.AuxiliaryTypes import AuxiliaryStreamDelta as StreamDelta  # noqa: E402
from agent.workspace.WorkspaceManager import WorkspaceManager  # noqa: E402


def _mock(handler) -> httpx.MockTransport:
    return httpx.MockTransport(handler)




class CanvasConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._cwd = os.getcwd()
        self._tmp = tempfile.mkdtemp(prefix="sjtuclaw_canvas_")
        os.chdir(self._tmp)

    def tearDown(self) -> None:
        os.chdir(self._cwd)
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_missing_returns_defaults(self) -> None:
        c = loadCanvasConfig()
        self.assertEqual(c.base_url, "https://oc.sjtu.edu.cn")
        self.assertEqual(c.token, "")
        self.assertFalse(c.hasToken)

    def test_valid_with_token(self) -> None:
        Path("config").mkdir(exist_ok=True)
        Path("config/canvas.json").write_text(
            json.dumps({"base_url": "https://oc.sjtu.edu.cn/", "token": "abc123"}),
            encoding="utf-8",
        )
        c = loadCanvasConfig()
        self.assertEqual(c.base_url, "https://oc.sjtu.edu.cn")  # trailing slash stripped
        self.assertEqual(c.token, "abc123")
        self.assertTrue(c.hasToken)

    def test_placeholder_token_not_has(self) -> None:
        c = CanvasConfig(token="YOUR_TOKEN_HERE")
        self.assertFalse(c.hasToken)


class CanvasClientTests(unittest.TestCase):
    def _client(self, handler) -> CanvasClient:
        return CanvasClient("https://oc.sjtu.edu.cn", "tok", transport=_mock(handler))

    def test_upload_strategy_marker(self) -> None:
        self.assertEqual(
            CanvasClient.UPLOAD_STRATEGY,
            "user_files_v3_confirm_fallback",
        )

    def test_missing_token_raises(self) -> None:
        with self.assertRaises(CanvasError) as cm:
            CanvasClient("https://oc.sjtu.edu.cn", "")
        self.assertEqual(cm.exception.code, "missing_token")

    def test_list_courses_pagination(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertIn("Bearer tok", request.headers["authorization"])
            p = request.url.path
            if p == "/api/v1/courses" and "page" not in (request.url.params or {}):
                # First page: 1 course + a Link rel=next pointing to page 2.
                return httpx.Response(
                    200,
                    json=[{"id": 1, "name": "Math", "course_code": "M101",
                           "term": {"name": "25Spring"}}],
                    headers={"link": '<https://oc.sjtu.edu.cn/api/v1/courses?page=2>; rel="next"'},
                )
            if p == "/api/v1/courses" and request.url.params.get("page") == "2":
                return httpx.Response(200, json=[{"id": 2, "name": "Phys", "course_code": "P101"}])
            return httpx.Response(404, json={"message": "nope"})
        courses = self._client(handler).listCourses()
        self.assertEqual([c["id"] for c in courses], [1, 2])
        self.assertEqual(courses[0]["term"], "25Spring")
        self.assertEqual(courses[1]["name"], "Phys")

    def test_invalid_token(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"message": "bad token"})
        with self.assertRaises(CanvasError) as cm:
            self._client(handler).listCourses()
        self.assertEqual(cm.exception.code, "invalid_token")

    def test_list_assignments(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=[
                {"id": 10, "name": "HW1", "due_at": "2026-09-01T00:00:00Z",
                 "html_url": "http://x/a", "points_possible": 10,
                 "submission_types": ["online_upload"], "workflow_state": "published"},
            ])
        a = self._client(handler).listAssignments(5)
        self.assertEqual(len(a), 1)
        self.assertEqual(a[0]["name"], "HW1")
        self.assertEqual(a[0]["points_possible"], 10)

    def test_get_assignment_detail(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/api/v1/courses/5/assignments/10")
            self.assertEqual(request.url.params.get("include[]"), "submission")
            return httpx.Response(200, json={
                "id": 10,
                "name": "HW1",
                "description": "<p>Read <b>carefully</b>.</p>",
                "due_at": "2026-09-01T00:00:00Z",
                "html_url": "https://oc.sjtu.edu.cn/courses/5/assignments/10",
                "points_possible": 10,
                "submission_types": ["online_upload"],
                "allowed_extensions": ["pdf"],
                "submission": {"id": 99, "workflow_state": "submitted", "attempt": 1},
            })
        detail = self._client(handler).getAssignmentDetail(5, 10)
        self.assertEqual(detail["name"], "HW1")
        self.assertEqual(detail["description_text"], "Read carefully.")
        self.assertEqual(detail["submission"]["workflow_state"], "submitted")

    def test_get_file_and_download(self) -> None:
        file_payload = {"id": 7, "filename": "notes.pdf", "display_name": "Notes",
                        "size": 1234, "content-type": "application/pdf",
                        "url": "https://files.sjtu.edu.cn/download/7"}
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/v1/files/7":
                return httpx.Response(200, json=file_payload)
            if request.url.path == "/download/7":
                return httpx.Response(200, content=b"%PDF-1.4 fake")
            return httpx.Response(404)
        tmp = tempfile.mkdtemp(prefix="sjtuclaw_cdl_")
        try:
            dest = str(Path(tmp) / "notes.pdf")
            saved = self._client(handler).downloadFile(7, dest)
            self.assertEqual(saved, dest)
            self.assertEqual(Path(dest).read_bytes(), b"%PDF-1.4 fake")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_upload_submission_file(self) -> None:
        tmp = tempfile.mkdtemp(prefix="sjtuclaw_cupload_")
        try:
            src = Path(tmp) / "report.pdf"
            src.write_bytes(b"%PDF fake")

            def handler(request: httpx.Request) -> httpx.Response:
                if request.url.path == "/api/v1/users/self/files":
                    self.assertIn("Bearer tok", request.headers["authorization"])
                    body = request.content.decode()
                    self.assertIn("name=report.pdf", body)
                    self.assertIn("on_duplicate=rename", body)
                    self.assertNotIn("submit_assignment", body)
                    return httpx.Response(200, json={
                        "upload_url": "https://oc.sjtu.edu.cn/upload",
                        "upload_params": {"key": "abc"},
                    })
                if request.url.path == "/upload":
                    self.assertNotIn("authorization", request.headers)
                    self.assertFalse(request.extensions.get("follow_redirects", False))
                    self.assertIn(b'name="file"; filename="report.pdf"', request.content)
                    return httpx.Response(
                        301,
                        headers={"location": "https://oc.sjtu.edu.cn/api/v1/files/123/create_success?uuid=abc"},
                    )
                if request.url.path == "/api/v1/files/123/create_success":
                    self.assertIn("Bearer tok", request.headers["authorization"])
                    return httpx.Response(200, json={
                        "id": 123,
                        "filename": "report.pdf",
                        "display_name": "report.pdf",
                        "size": 9,
                        "content-type": "application/pdf",
                    })
                return httpx.Response(404, json={"message": "nope"})

            uploaded = self._client(handler).uploadSubmissionFile(5, 10, str(src))
            self.assertEqual(uploaded["id"], 123)
            self.assertEqual(uploaded["content_type"], "application/pdf")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_upload_init_error_includes_endpoint(self) -> None:
        tmp = tempfile.mkdtemp(prefix="sjtuclaw_cupload_error_")
        try:
            src = Path(tmp) / "report.pdf"
            src.write_bytes(b"%PDF fake")

            def handler(request: httpx.Request) -> httpx.Response:
                self.assertEqual(request.url.path, "/api/v1/users/self/files")
                return httpx.Response(500, json=[{
                    "message": "An error occurred.",
                    "error_code": "internal_server_error",
                }])

            with self.assertRaises(CanvasError) as caught:
                self._client(handler).uploadSubmissionFile(5, 10, str(src))
            self.assertIn("POST /api/v1/users/self/files", caught.exception.message)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_upload_confirmation_falls_back_to_post(self) -> None:
        tmp = tempfile.mkdtemp(prefix="sjtuclaw_cupload_confirm_")
        try:
            src = Path(tmp) / "report.pdf"
            src.write_bytes(b"%PDF fake")
            confirmation_methods: list[str] = []

            def handler(request: httpx.Request) -> httpx.Response:
                if request.url.path == "/api/v1/users/self/files":
                    return httpx.Response(200, json={
                        "upload_url": "https://oc.sjtu.edu.cn/upload",
                        "upload_params": {"key": "abc"},
                    })
                if request.url.path == "/upload":
                    return httpx.Response(
                        301,
                        headers={
                            "location": (
                                "https://oc.sjtu.edu.cn/api/v1/files/123/"
                                "create_success?uuid=secret"
                            ),
                        },
                    )
                if request.url.path == "/api/v1/files/123/create_success":
                    confirmation_methods.append(request.method)
                    if request.method == "GET":
                        return httpx.Response(500, json=[{
                            "message": "An error occurred.",
                            "error_code": "internal_server_error",
                        }])
                    return httpx.Response(200, json={
                        "id": 123,
                        "filename": "report.pdf",
                        "display_name": "report.pdf",
                        "size": 9,
                        "content-type": "application/pdf",
                    })
                if request.url.path == "/api/v1/files/123":
                    return httpx.Response(404, json={"message": "not ready"})
                return httpx.Response(404, json={"message": "nope"})

            uploaded = self._client(handler).uploadSubmissionFile(5, 10, str(src))
            self.assertEqual(uploaded["id"], 123)
            self.assertEqual(confirmation_methods, ["GET", "POST"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_upload_confirmation_uses_file_if_get_finalized_before_500(self) -> None:
        tmp = tempfile.mkdtemp(prefix="sjtuclaw_cupload_confirm_probe_")
        try:
            src = Path(tmp) / "report.pdf"
            src.write_bytes(b"%PDF fake")
            confirmation_methods: list[str] = []

            def handler(request: httpx.Request) -> httpx.Response:
                if request.url.path == "/api/v1/users/self/files":
                    return httpx.Response(200, json={
                        "upload_url": "https://oc.sjtu.edu.cn/upload",
                        "upload_params": {},
                    })
                if request.url.path == "/upload":
                    return httpx.Response(
                        301,
                        headers={
                            "location": (
                                "https://oc.sjtu.edu.cn/api/v1/files/123/"
                                "create_success?uuid=secret"
                            ),
                        },
                    )
                if request.url.path == "/api/v1/files/123/create_success":
                    confirmation_methods.append(request.method)
                    return httpx.Response(500, json={"message": "serialization failed"})
                if request.url.path == "/api/v1/files/123":
                    return httpx.Response(200, json={
                        "id": 123,
                        "filename": "report.pdf",
                        "display_name": "report.pdf",
                        "size": 9,
                        "content-type": "application/pdf",
                    })
                return httpx.Response(404, json={"message": "nope"})

            uploaded = self._client(handler).uploadSubmissionFile(5, 10, str(src))
            self.assertEqual(uploaded["id"], 123)
            self.assertEqual(confirmation_methods, ["GET"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_get_error_includes_endpoint_without_query_secret(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, json={"message": "failed"})

        with self.assertRaises(CanvasError) as caught:
            self._client(handler)._getJson(
                "https://oc.sjtu.edu.cn/api/v1/files/123/create_success?uuid=secret",
            )
        self.assertIn("GET https://oc.sjtu.edu.cn/api/v1/files/123/create_success", caught.exception.message)
        self.assertNotIn("secret", caught.exception.message)

    def test_submit_assignment_online_upload(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/api/v1/courses/5/assignments/10/submissions")
            body = request.content.decode()
            self.assertIn("submission%5Bsubmission_type%5D=online_upload", body)
            self.assertIn("submission%5Bfile_ids%5D%5B%5D=123", body)
            self.assertIn("comment%5Btext_comment%5D=done", body)
            return httpx.Response(200, json={
                "id": 55,
                "assignment_id": 10,
                "user_id": 7,
                "workflow_state": "submitted",
                "submission_type": "online_upload",
                "attempt": 2,
            })

        submitted = self._client(handler).submitAssignment(
            5, 10, "online_upload", file_ids=[123], comment="done",
        )
        self.assertEqual(submitted["id"], 55)
        self.assertEqual(submitted["workflow_state"], "submitted")




if __name__ == "__main__":
    unittest.main(verbosity=2)
