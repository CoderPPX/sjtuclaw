"""Step 8 tool tests.

Covers the README §8.2/§8.3 tool set directly via tool.execute():
  - create_file / overwrite_file / edit_file
  - new_shell / run_command (stateful reuse, cwd-escape termination)
  - copy_attachment_to_workspace (session isolation, sandbox)
  - PathResolver sandbox on every write tool

Runs with: python -m unittest tests.test_step8_tools -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

# Make the project root importable when running from anywhere.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.tools.ToolCall import ToolCall
from agent.tools.WorkspaceTools import (  # noqa: E402
    CopyAttachmentTool,
    CreateFileTool,
    DownloadTool,
    EditFileTool,
    GetWorkspaceTool,
    NewShellTool,
    OverwriteFileTool,
    ReadFileTool,
    RunCommandTool,
    SearchFileTool,
    ShellManager,
)
from agent.workspace.WorkspaceManager import WorkspaceManager  # noqa: E402
from gateway.AttachmentStore import AttachmentIndex, AttachmentStore  # noqa: E402
from gateway.DownloadRegistry import DownloadRegistry  # noqa: E402


def _call(tool_name: str, args: dict, session_id: str) -> ToolCall:
    return ToolCall(tool_name=tool_name, arguments=args, session_id=session_id)


class Step8ToolTests(unittest.TestCase):
    """Each test gets a fresh temp workspace bound to a session."""

    def setUp(self) -> None:
        self._cwd = os.getcwd()
        self._tmp = tempfile.mkdtemp(prefix="sjtuclaw_step8_")
        os.chdir(self._tmp)
        self.ws_root = Path(self._tmp) / "workspace"
        self.ws_root.mkdir(parents=True, exist_ok=True)
        self.session = "test-session-step8"
        self.wm = WorkspaceManager()
        self.wm.bindWorkspace(self.session, str(self.ws_root))
        self.shells = ShellManager()
        self.store = AttachmentStore()
        self.idx = AttachmentIndex(self.store)
        self.reg = DownloadRegistry()

    def tearDown(self) -> None:
        os.chdir(self._cwd)
        shutil.rmtree(self._tmp, ignore_errors=True)

    # ── create_file ─────────────────────────────────────────────────────────

    def test_create_file_success(self) -> None:
        tool = CreateFileTool(self.wm)
        r = tool.execute(_call("create_file", {"path": "a.txt", "content": "hi"}, self.session))
        self.assertFalse(r.is_error, r.result)
        self.assertEqual((self.ws_root / "a.txt").read_text(), "hi")

    def test_create_file_exists_error(self) -> None:
        (self.ws_root / "a.txt").write_text("old")
        tool = CreateFileTool(self.wm)
        r = tool.execute(_call("create_file", {"path": "a.txt", "content": "new"}, self.session))
        self.assertTrue(r.is_error)
        self.assertIn("already exists", r.result)
        # Original content untouched.
        self.assertEqual((self.ws_root / "a.txt").read_text(), "old")

    def test_create_file_creates_parent_dirs(self) -> None:
        tool = CreateFileTool(self.wm)
        r = tool.execute(_call("create_file", {"path": "sub/deep/c.txt", "content": "x"}, self.session))
        self.assertFalse(r.is_error, r.result)
        self.assertEqual((self.ws_root / "sub/deep/c.txt").read_text(), "x")

    # ── overwrite_file ──────────────────────────────────────────────────────

    def test_overwrite_file_replace(self) -> None:
        (self.ws_root / "b.txt").write_text("old")
        tool = OverwriteFileTool(self.wm)
        r = tool.execute(_call("overwrite_file", {"path": "b.txt", "content": "new"}, self.session))
        self.assertFalse(r.is_error, r.result)
        self.assertIn("Overwritten", r.result)
        self.assertEqual((self.ws_root / "b.txt").read_text(), "new")

    def test_overwrite_file_create_if_missing(self) -> None:
        tool = OverwriteFileTool(self.wm)
        r = tool.execute(_call("overwrite_file", {"path": "new.txt", "content": "n"}, self.session))
        self.assertFalse(r.is_error, r.result)
        self.assertIn("Created", r.result)
        self.assertEqual((self.ws_root / "new.txt").read_text(), "n")

    # ── edit_file ───────────────────────────────────────────────────────────

    def test_edit_file_unique(self) -> None:
        (self.ws_root / "e.txt").write_text("alpha\nbeta\ngamma\n")
        tool = EditFileTool(self.wm)
        r = tool.execute(_call("edit_file",
                               {"path": "e.txt", "old_string": "beta", "new_string": "BETA"},
                               self.session))
        self.assertFalse(r.is_error, r.result)
        self.assertEqual((self.ws_root / "e.txt").read_text(), "alpha\nBETA\ngamma\n")

    def test_edit_file_replace_all(self) -> None:
        (self.ws_root / "e.txt").write_text("x\nx\nx\n")
        tool = EditFileTool(self.wm)
        r = tool.execute(_call("edit_file",
                               {"path": "e.txt", "old_string": "x", "new_string": "y", "replace_all": True},
                               self.session))
        self.assertFalse(r.is_error, r.result)
        self.assertIn("3", r.result)
        self.assertEqual((self.ws_root / "e.txt").read_text(), "y\ny\ny\n")

    def test_edit_file_not_unique_error(self) -> None:
        (self.ws_root / "e.txt").write_text("x\nx\n")
        tool = EditFileTool(self.wm)
        r = tool.execute(_call("edit_file",
                               {"path": "e.txt", "old_string": "x", "new_string": "y"},
                               self.session))
        self.assertTrue(r.is_error)
        self.assertIn("not unique", r.result)

    def test_edit_file_not_found_error(self) -> None:
        (self.ws_root / "e.txt").write_text("abc\n")
        tool = EditFileTool(self.wm)
        r = tool.execute(_call("edit_file",
                               {"path": "e.txt", "old_string": "zzz", "new_string": "y"},
                               self.session))
        self.assertTrue(r.is_error)
        self.assertIn("not found", r.result)

    def test_edit_file_identical_error(self) -> None:
        (self.ws_root / "e.txt").write_text("abc\n")
        tool = EditFileTool(self.wm)
        r = tool.execute(_call("edit_file",
                               {"path": "e.txt", "old_string": "abc", "new_string": "abc"},
                               self.session))
        self.assertTrue(r.is_error)

    def test_edit_file_empty_old_string_error(self) -> None:
        (self.ws_root / "e.txt").write_text("abc\n")
        tool = EditFileTool(self.wm)
        r = tool.execute(_call("edit_file",
                               {"path": "e.txt", "old_string": "", "new_string": "y"},
                               self.session))
        self.assertTrue(r.is_error)

    # ── sandbox ─────────────────────────────────────────────────────────────

    def test_create_file_rejects_traversal(self) -> None:
        tool = CreateFileTool(self.wm)
        r = tool.execute(_call("create_file", {"path": "../escape.txt", "content": "x"}, self.session))
        self.assertTrue(r.is_error)
        # ../escape.txt from ws_root resolves to <tmp>/escape.txt - must not exist.
        self.assertFalse((Path(self._tmp) / "escape.txt").exists())

    def test_create_file_rejects_absolute(self) -> None:
        tool = CreateFileTool(self.wm)
        r = tool.execute(_call("create_file", {"path": "/etc/evil.txt", "content": "x"}, self.session))
        self.assertTrue(r.is_error)

    def test_edit_file_rejects_traversal(self) -> None:
        tool = EditFileTool(self.wm)
        r = tool.execute(_call("edit_file",
                               {"path": "../escape", "old_string": "a", "new_string": "b"},
                               self.session))
        self.assertTrue(r.is_error)

    # ── shell: new_shell + reusable run_command ─────────────────────────────

    def test_run_command_without_shell_errors(self) -> None:
        tool = RunCommandTool(self.wm, self.shells)
        r = tool.execute(_call("run_command", {"command": "echo hi"}, self.session))
        self.assertTrue(r.is_error)
        self.assertIn("new_shell", r.result)

    def test_new_shell_then_run_command(self) -> None:
        NewShellTool(self.wm, self.shells).execute(_call("new_shell", {}, self.session))
        tool = RunCommandTool(self.wm, self.shells)
        r = tool.execute(_call("run_command", {"command": "echo hello"}, self.session))
        self.assertFalse(r.is_error, r.result)
        self.assertIn("hello", r.result)
        self.assertIn("exit_code=0", r.result)
        self.assertIn("cwd=", r.result)

    def test_shell_cwd_persists(self) -> None:
        NewShellTool(self.wm, self.shells).execute(_call("new_shell", {}, self.session))
        tool = RunCommandTool(self.wm, self.shells)
        (self.ws_root / "sub").mkdir()
        tool.execute(_call("run_command", {"command": "cd sub"}, self.session))
        r = tool.execute(_call("run_command", {"command": "pwd"}, self.session))
        self.assertFalse(r.is_error, r.result)
        self.assertIn("/sub", r.result)

    def test_shell_env_persists(self) -> None:
        NewShellTool(self.wm, self.shells).execute(_call("new_shell", {}, self.session))
        tool = RunCommandTool(self.wm, self.shells)
        tool.execute(_call("run_command", {"command": "export FOO=bar"}, self.session))
        r = tool.execute(_call("run_command", {"command": "echo $FOO"}, self.session))
        self.assertFalse(r.is_error, r.result)
        self.assertIn("bar", r.result)

    def test_shell_timeout_does_not_crash(self) -> None:
        NewShellTool(self.wm, self.shells).execute(_call("new_shell", {}, self.session))
        tool = RunCommandTool(self.wm, self.shells)
        r = tool.execute(_call("run_command", {"command": "sleep 5", "timeout": 1}, self.session))
        # A timeout surfaces a normal result (with a marker), not a crash.
        self.assertFalse(r.is_error, r.result)
        self.assertIn("timed out", r.result)

    def test_shell_cwd_escape_terminates(self) -> None:
        NewShellTool(self.wm, self.shells).execute(_call("new_shell", {}, self.session))
        tool = RunCommandTool(self.wm, self.shells)
        r = tool.execute(_call("run_command", {"command": "cd /etc"}, self.session))
        self.assertTrue(r.is_error)
        self.assertIn("escaped workspace", r.result)
        # Shell is gone now.
        r2 = tool.execute(_call("run_command", {"command": "pwd"}, self.session))
        self.assertTrue(r2.is_error)
        self.assertIn("new_shell", r2.result)

    def test_new_shell_closes_prior_shell(self) -> None:
        ns = NewShellTool(self.wm, self.shells)
        ns.execute(_call("new_shell", {}, self.session))
        first = self.shells.get(self.session)
        ns.execute(_call("new_shell", {}, self.session))
        second = self.shells.get(self.session)
        self.assertIsNotNone(second)
        self.assertIsNot(first, second)

    # ── copy_attachment_to_workspace ────────────────────────────────────────

    def test_copy_attachment_success(self) -> None:
        aid = self.store.save(self.session, "note.txt", b"attachment-body")
        tool = CopyAttachmentTool(self.wm, self.idx)
        r = tool.execute(_call("copy_attachment_to_workspace",
                               {"attachment_id": aid, "target_path": "copied.txt"},
                               self.session))
        self.assertFalse(r.is_error, r.result)
        self.assertEqual((self.ws_root / "copied.txt").read_bytes(), b"attachment-body")

    def test_copy_attachment_wrong_session_fails(self) -> None:
        aid = self.store.save(self.session, "note.txt", b"body")
        tool = CopyAttachmentTool(self.wm, self.idx)
        r = tool.execute(_call("copy_attachment_to_workspace",
                               {"attachment_id": aid, "target_path": "x.txt"},
                               "other-session"))
        # other-session has no workspace and no attachment -> error.
        self.assertTrue(r.is_error)

    def test_copy_attachment_outside_workspace_fails(self) -> None:
        aid = self.store.save(self.session, "note.txt", b"body")
        tool = CopyAttachmentTool(self.wm, self.idx)
        r = tool.execute(_call("copy_attachment_to_workspace",
                               {"attachment_id": aid, "target_path": "../escape.txt"},
                               self.session))
        self.assertTrue(r.is_error)
        self.assertFalse((Path(self._tmp).parent / "escape.txt").exists())

    def test_copy_attachment_missing_id_fails(self) -> None:
        tool = CopyAttachmentTool(self.wm, self.idx)
        r = tool.execute(_call("copy_attachment_to_workspace",
                               {"attachment_id": "nope", "target_path": "x.txt"},
                               self.session))
        self.assertTrue(r.is_error)
        self.assertIn("not found", r.result.lower())

    # ── download + read + search smoke ──────────────────────────────────────

    def test_create_download_registers(self) -> None:
        (self.ws_root / "d.txt").write_text("download me")
        tool = DownloadTool(self.wm, self.reg)
        r = tool.execute(_call("create_download", {"path": "d.txt"}, self.session))
        self.assertFalse(r.is_error, r.result)
        self.assertIn("download_id=", r.result)

    def test_read_and_search(self) -> None:
        (self.ws_root / "r.txt").write_text("foo bar baz\n")
        self.assertEqual(ReadFileTool(self.wm).execute(
            _call("read_file", {"path": "r.txt"}, self.session)).result, "foo bar baz\n")
        sr = SearchFileTool(self.wm).execute(
            _call("search_file", {"pattern": "bar"}, self.session))
        self.assertFalse(sr.is_error, sr.result)
        self.assertIn("bar", sr.result)

    def test_get_workspace(self) -> None:
        r = GetWorkspaceTool(self.wm).execute(_call("get_workspace", {}, self.session))
        self.assertFalse(r.is_error, r.result)
        self.assertEqual(r.result, str(self.ws_root))

    def test_shell_lazy_restore_after_restart(self) -> None:
        # Persisted shell state (cwd + env) survives a process restart via
        # ShellManager.get() lazy restore (README §8.3).
        state = self.shells.start(self.session, self.ws_root)
        state.env_file.write_text("export FOO=bar\n", encoding="utf-8")
        from agent.tools.WorkspaceTools import ShellManager
        sm2 = ShellManager()  # fresh in-memory _shells (simulates restart)
        restored = sm2.get(self.session)
        self.assertIsNotNone(restored)
        self.assertEqual(restored.cwd, self.ws_root)
        self.assertIn("FOO=bar", restored.env_file.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
