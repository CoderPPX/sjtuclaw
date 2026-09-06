"""Tests for the SJTU auth router (gateway/AuthRouter.py).

Covers:
  - GET /auth/sjtu/status: per-site configured flags (and optional probe)
  - POST /auth/sjtu/{site}/begin: login URL + capture domain from recipes; 404 unknown
  - POST /auth/sjtu/jcourse: validates + persists a pasted key (mock client);
    rejects blank/placeholder keys
  - SJTUAuthCapture completeness heuristic (pure logic, no Qt window)

Runs with: python -m unittest tests.test_auth_router -v
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from gateway.AuthRouter import AuthRouter  # noqa: E402
from agent.integrations.sjtu.JCourseClient import JCourseError  # noqa: E402


def _makeApp() -> FastAPI:
    app = FastAPI()
    app.include_router(AuthRouter().createRouter())
    return app


class AuthRouterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._cwd = Path.cwd()
        os.chdir(self._tmp.name)

    def tearDown(self) -> None:
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def _writeConfig(self, payload: dict) -> None:
        config_dir = Path("config")
        config_dir.mkdir(exist_ok=True)
        (config_dir / "sjtu.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

    def test_status_defaults_all_unconfigured(self) -> None:
        client = TestClient(_makeApp())
        resp = client.get("/auth/sjtu/status")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertFalse(data["jcourse"]["configured"])
        self.assertFalse(data["jwxt"]["configured"])
        self.assertFalse(data["icourse"]["configured"])
        self.assertFalse(data["my_sjtu"]["enabled"])

    def test_status_reflects_config(self) -> None:
        self._writeConfig({
            "jcourse": {"api_key": "jc_x"},
            "jwxt": {"cookies": {"JSESSIONID": "s"}},
            "icourse": {"cookies": {"NTESSTUDYSI": "k", "STUDY_INFO": "u"}},
            "my_sjtu": {"enabled": True},
        })
        client = TestClient(_makeApp())
        data = client.get("/auth/sjtu/status").json()
        self.assertTrue(data["jcourse"]["configured"])
        self.assertTrue(data["jwxt"]["configured"])
        self.assertTrue(data["icourse"]["configured"])
        self.assertTrue(data["my_sjtu"]["enabled"])

    def test_status_probe_maps_liveness(self) -> None:
        self._writeConfig({"jcourse": {"api_key": "jc_x"}})
        with mock.patch("gateway.AuthRouter.JCourseClient") as fake_cls:
            fake_cls.return_value.getCurrentUser.return_value = {"id": 1, "username": "u"}
            client = TestClient(_makeApp())
            data = client.get("/auth/sjtu/status?probe=1").json()
            self.assertTrue(data["jcourse"]["valid"])
            fake_cls.return_value.getCurrentUser.side_effect = JCourseError("invalid_token", "401")
            data = client.get("/auth/sjtu/status?probe=1").json()
            self.assertFalse(data["jcourse"]["valid"])

    def test_begin_returns_recipe(self) -> None:
        client = TestClient(_makeApp())
        resp = client.post("/auth/sjtu/jwxt/begin")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["site"], "jwxt")
        self.assertIn("i.sjtu.edu.cn", data["login_url"])
        self.assertEqual(data["capture_domain"], "i.sjtu.edu.cn")

    def test_begin_unknown_site_404(self) -> None:
        client = TestClient(_makeApp())
        resp = client.post("/auth/sjtu/nope/begin")
        self.assertEqual(resp.status_code, 404)

    def test_jcourse_save_validates_and_persists(self) -> None:
        with mock.patch("gateway.AuthRouter.JCourseClient") as fake_cls:
            fake_cls.return_value.getCurrentUser.return_value = {
                "id": 32463, "username": "hash", "role": "user",
            }
            client = TestClient(_makeApp())
            resp = client.post("/auth/sjtu/jcourse", json={"api_key": "jc_new"})
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.json()["saved"])
            saved = json.loads(Path("config/sjtu.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["jcourse"]["api_key"], "jc_new")

    def test_jcourse_save_triggers_reloader(self) -> None:
        """Settings->认证 must hot-reload the runtime so tools appear immediately."""
        calls: list[str] = []
        with mock.patch("gateway.AuthRouter.JCourseClient") as fake_cls:
            fake_cls.return_value.getCurrentUser.return_value = {"id": 1, "username": "u"}
            app = FastAPI()
            app.include_router(AuthRouter(sjtu_reloader=lambda: calls.append("reloaded")).createRouter())
            client = TestClient(app)
            resp = client.post("/auth/sjtu/jcourse", json={"api_key": "jc_new"})
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(calls, ["reloaded"])

    def test_jcourse_save_failure_does_not_reload(self) -> None:
        calls: list[str] = []
        with mock.patch("gateway.AuthRouter.JCourseClient") as fake_cls:
            fake_cls.return_value.getCurrentUser.side_effect = JCourseError("invalid_token", "401")
            app = FastAPI()
            app.include_router(AuthRouter(sjtu_reloader=lambda: calls.append("reloaded")).createRouter())
            client = TestClient(app)
            resp = client.post("/auth/sjtu/jcourse", json={"api_key": "jc_bad"})
            self.assertEqual(resp.status_code, 400)
            self.assertEqual(calls, [])

    def test_jcourse_save_rejects_blank_and_placeholder(self) -> None:
        client = TestClient(_makeApp())
        for key in ("", "   ", "YOUR_JC_API_KEY"):
            resp = client.post("/auth/sjtu/jcourse", json={"api_key": key})
            self.assertEqual(resp.status_code, 400, f"key={key!r}")

    def test_jcourse_save_rejects_invalid_key(self) -> None:
        with mock.patch("gateway.AuthRouter.JCourseClient") as fake_cls:
            fake_cls.return_value.getCurrentUser.side_effect = JCourseError("invalid_token", "401")
            client = TestClient(_makeApp())
            resp = client.post("/auth/sjtu/jcourse", json={"api_key": "jc_bad"})
            self.assertEqual(resp.status_code, 400)


class AuthCaptureLogicTests(unittest.TestCase):
    """Pure-logic tests for SJTUAuthCapture without a real Qt window."""

    def setUp(self) -> None:
        from app.webgui.SJTUAuthCapture import SJTUAuthCapture
        self._cls = SJTUAuthCapture

    def _capture(self, site: str) -> object:
        from agent.integrations.sjtu.CaptureRecipes import CAPTURE_RECIPES
        obj = object.__new__(self._cls)
        obj._accumulated = {s: {} for s in CAPTURE_RECIPES}
        return obj

    def test_icourse_requires_all_session_cookies(self) -> None:
        from agent.integrations.sjtu.CaptureRecipes import CAPTURE_RECIPES
        capture = self._capture("icourse")
        recipe = CAPTURE_RECIPES["icourse"]
        # partial session -> not complete
        self.assertFalse(capture._sessionComplete(recipe, {"NTESSTUDYSI": "k"}))
        full = {
            "NTESSTUDYSI": "k", "STUDY_INFO": "u",
            "STUDY_SESS": "s", "STUDY_PERSIST": "p",
        }
        self.assertTrue(capture._sessionComplete(recipe, full))
        # missing one -> not complete even with extra cookies
        full.pop("STUDY_PERSIST")
        self.assertFalse(capture._sessionComplete(recipe, full))

    def test_jwxt_min_cookie_threshold(self) -> None:
        from agent.integrations.sjtu.CaptureRecipes import CAPTURE_RECIPES
        capture = self._capture("jwxt")
        recipe = CAPTURE_RECIPES["jwxt"]
        self.assertFalse(capture._sessionComplete(recipe, {"keepalive": "x"}))
        self.assertTrue(capture._sessionComplete(recipe, {"a": "1", "b": "2", "c": "3"}))


if __name__ == "__main__":
    unittest.main()
