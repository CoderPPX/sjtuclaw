"""CommandRouter tests: /commands/search, /complete, /dispatch via FastAPI TestClient."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.runtime.commands.CommandRegistry import CommandRegistry  # noqa: E402
from app.runtime.commands.Completer import PathCompleter  # noqa: E402
from app.runtime.commands.SessionCommands import buildSessionCommands  # noqa: E402
from gateway.GatewayServer import createGatewayApp  # noqa: E402
from gateway.LocalFilesystemAccessor import LocalDirectoryLister  # noqa: E402


def _makeClient():
    pc = PathCompleter(LocalDirectoryLister(), home_dir=str(Path.home()), cwd=str(Path.cwd()))
    reg = CommandRegistry()
    reg.registerAll(buildSessionCommands(pc))
    app = createGatewayApp(None, None, command_registry=reg)
    return TestClient(app), reg


class CommandRouterTest(unittest.TestCase):
    def setUp(self):
        self.client, _ = _makeClient()

    def test_search_empty_lists_all(self):
        r = self.client.get("/commands/search?q=")
        self.assertEqual(r.status_code, 200)
        names = [c["name"] for c in r.json()]
        self.assertIn("session new", names)
        self.assertEqual(len(names), 5)

    def test_search_fuzzy(self):
        r = self.client.get("/commands/search?q=ses")
        names = [c["name"] for c in r.json()]
        self.assertIn("session new", names)
        self.assertTrue(all("session" in n for n in names))

    def test_complete_slash(self):
        r = self.client.get("/commands/complete", params={"input": "/"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        labels = [i["label"] for i in body["items"]]
        self.assertIn("session new", labels)
        self.assertEqual(body["replace_from"], 1)

    def test_complete_path_value(self):
        # /tmp exists on every POSIX system
        r = self.client.get("/commands/complete", params={"input": "/session new --workspace /tm"})
        body = r.json()
        self.assertEqual(body["kind"], "values")
        self.assertTrue(any(i["insert"] == "/tmp/" for i in body["items"]))

    def test_dispatch_create_session_no_args(self):
        r = self.client.post("/commands/dispatch", json={"input": "/session new"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["kind"], "intent")
        self.assertEqual(body["intent"]["kind"], "create_session")
        self.assertIsNone(body["intent"]["workspace"])

    def test_dispatch_create_session_with_args(self):
        r = self.client.post("/commands/dispatch", json={"input": "/session new --workspace /tmp --name t"})
        body = r.json()
        self.assertEqual(body["intent"]["kind"], "create_session")
        self.assertEqual(body["intent"]["workspace"], "/tmp")
        self.assertEqual(body["intent"]["name"], "t")

    def test_dispatch_switch(self):
        r = self.client.post("/commands/dispatch", json={"input": "/session switch abc"})
        body = r.json()
        self.assertEqual(body["intent"]["kind"], "switch_session")
        self.assertEqual(body["intent"]["session_id"], "abc")

    def test_dispatch_error_unknown(self):
        r = self.client.post("/commands/dispatch", json={"input": "/foobar"})
        body = r.json()
        self.assertEqual(body["kind"], "error")

    def test_command_info_has_params(self):
        r = self.client.get("/commands/search?q=")
        new = next(c for c in r.json() if c["name"] == "session new")
        flags = [p["flag"] for p in new["params"] if p["flag"]]
        self.assertIn("--workspace", flags)
        self.assertIn("--name", flags)


if __name__ == "__main__":
    unittest.main()
