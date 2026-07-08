"""Step 8 Gateway tests: Approval API + timeout + reject-reason, and the
Download API (registry -> Gateway fetch).

Uses FastAPI TestClient against minimal apps mounting only the approval and
download routers, so no full runtime build is required.

Runs with: python -m unittest tests.test_step8_gateway -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from agent.approval.ApprovalManager import ApprovalManager  # noqa: E402
from agent.tools.ToolCall import ToolCall  # noqa: E402
from agent.tools.WorkspaceTools import DownloadTool  # noqa: E402
from agent.workspace.WorkspaceManager import WorkspaceManager  # noqa: E402
from gateway.ApprovalRouter import createApprovalRouter  # noqa: E402
from gateway.DownloadRegistry import DownloadRegistry  # noqa: E402
from gateway.DownloadRouter import createDownloadRouter  # noqa: E402


class Step8GatewayTests(unittest.TestCase):
    def setUp(self) -> None:
        self._cwd = os.getcwd()
        self._tmp = tempfile.mkdtemp(prefix="sjtuclaw_step8gw_")
        os.chdir(self._tmp)
        self.ws = Path(self._tmp) / "ws"
        self.ws.mkdir()
        self.sid = "s8gw"
        self.wm = WorkspaceManager()
        self.wm.bindWorkspace(self.sid, str(self.ws))
        # timeout_seconds large so nothing auto-expires mid-test.
        self.am = ApprovalManager(timeout_seconds=3600)
        self.am.interactive = False
        self.reg = DownloadRegistry()
        app = FastAPI()
        app.include_router(createApprovalRouter(self.am))
        app.include_router(createDownloadRouter(self.reg))
        self.client = TestClient(app)

    def tearDown(self) -> None:
        os.chdir(self._cwd)
        shutil.rmtree(self._tmp, ignore_errors=True)

    # ── Approval API ────────────────────────────────────────────────────────

    def test_list_approvals_empty(self) -> None:
        r = self.client.get("/approvals")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), [])

    def test_create_list_reject_with_reason(self) -> None:
        a = self.am.createApproval(self.sid, "tc1", "create_file", {"path": "a.txt"})
        r = self.client.get("/approvals")
        self.assertEqual(r.status_code, 200)
        ids = [x["approval_id"] for x in r.json()]
        self.assertIn(a.approval_id, ids)

        rj = self.client.post(f"/approvals/{a.approval_id}/reject", json={"reason": "not allowed"})
        self.assertEqual(rj.status_code, 200)
        body = rj.json()
        self.assertEqual(body["status"], "rejected")
        self.assertEqual(body["reason"], "not allowed")

        g = self.client.get(f"/approvals/{a.approval_id}")
        self.assertEqual(g.json()["status"], "rejected")
        self.assertEqual(g.json()["reason"], "not allowed")

    def test_approve(self) -> None:
        a = self.am.createApproval(self.sid, "tc2", "edit_file", {"path": "b.txt"})
        r = self.client.post(f"/approvals/{a.approval_id}/approve")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "approved")

    def test_approve_not_found(self) -> None:
        r = self.client.post("/approvals/nope/approve")
        self.assertEqual(r.status_code, 404)

    # ── Approval timeout ────────────────────────────────────────────────────

    def test_timeout_expires_pending(self) -> None:
        am = ApprovalManager(timeout_seconds=1)
        am.interactive = False
        a = am.createApproval(self.sid, "tc3", "run_command", {"command": "echo"})
        self.assertEqual(a.status, "pending")
        time.sleep(1.2)
        # listAll triggers lazy expiry.
        items = am.listAll()
        matched = [x for x in items if x.approval_id == a.approval_id]
        self.assertTrue(matched)
        self.assertEqual(matched[0].status, "expired")

    # ── Download API ────────────────────────────────────────────────────────

    def test_download_via_registry(self) -> None:
        f = self.ws / "report.txt"
        f.write_text("download-me")
        did = self.reg.register(f)
        r = self.client.get(f"/downloads/{did}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.text, "download-me")

    def test_download_not_found(self) -> None:
        r = self.client.get("/downloads/bogus")
        self.assertEqual(r.status_code, 404)

    def test_download_list(self) -> None:
        f = self.ws / "a.txt"
        f.write_text("x")
        self.reg.register(f)
        r = self.client.get("/downloads")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()[0]["filename"], "a.txt")

    def test_download_tool_registers_and_is_fetchable(self) -> None:
        """create_download tool hands the file to the shared registry, and the
        Gateway can then serve it."""
        f = self.ws / "out.txt"
        f.write_text("payload")
        tool = DownloadTool(self.wm, self.reg)
        r = tool.execute(ToolCall(tool_name="create_download",
                                  arguments={"path": "out.txt"}, session_id=self.sid))
        self.assertFalse(r.is_error, r.result)
        # Extract download_id from the tool result string.
        did = r.result.split("download_id=")[1].split(",")[0]
        g = self.client.get(f"/downloads/{did}")
        self.assertEqual(g.status_code, 200)
        self.assertEqual(g.text, "payload")


if __name__ == "__main__":
    unittest.main(verbosity=2)
