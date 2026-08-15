"""Tests for unified file input: /file command, AttachmentService persistence,
LocalFileReader, PathCompleter files mode, positional completion, and
ContextBuilder attachment injection (the 'attachments reach the LLM' fix)."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import gateway.AttachmentStore as AS  # noqa: E402
from agent.attachments.Attachment import SOURCE_FILE_COMMAND  # noqa: E402
from agent.attachments.FileReader import FileReadError  # noqa: E402
from agent.context.ContextBuilder import ContextBuilder  # noqa: E402
from agent.context.RuntimeConfig import RuntimeConfig  # noqa: E402
from agent.sessions.Session import Session  # noqa: E402
from app.runtime.commands.CommandRegistry import CommandRegistry  # noqa: E402
from app.runtime.commands.Completer import PathCompleter  # noqa: E402
from app.runtime.commands.FileCommands import buildFileCommands  # noqa: E402
from gateway.AttachmentStore import AttachmentIndex, AttachmentStore  # noqa: E402
from gateway.LocalFileReader import LocalFileReader  # noqa: E402


class FakeFileLister:
    def __init__(self, entries):
        self.entries = {k.rstrip("/") or "/": list(v) for k, v in entries.items()}

    def listEntries(self, path):
        key = path.rstrip("/") or "/"
        if key not in self.entries:
            raise FileNotFoundError(path)
        return list(self.entries[key])


# ── AttachmentService persistence ────────────────────────────────────────────

class AttachmentServicePersistenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._orig = AS.ATTACHMENTS_ROOT
        AS.ATTACHMENTS_ROOT = Path(self.tmp)
        self.store = AttachmentStore()
        self.idx = AttachmentIndex(self.store)

    def tearDown(self):
        AS.ATTACHMENTS_ROOT = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_create_and_reload(self):
        a = self.idx.createAttachment("s1", b"hello", "f.txt", "text/plain",
                                      SOURCE_FILE_COMMAND, "/tmp/f.txt")
        self.assertEqual(a.source, SOURCE_FILE_COMMAND)
        self.assertEqual(a.original_path, "/tmp/f.txt")
        # Simulate restart: a fresh index loads index.json from disk.
        idx2 = AttachmentIndex(self.store)
        lst = idx2.list("s1")
        self.assertEqual(len(lst), 1)
        self.assertEqual(lst[0].source, SOURCE_FILE_COMMAND)
        self.assertEqual(lst[0].original_path, "/tmp/f.txt")
        self.assertEqual(idx2.loadContent("s1", a.attachment_id), b"hello")

    def test_delete_persists(self):
        a = self.idx.createAttachment("s1", b"x", "f.txt", "text/plain", "web_upload")
        self.idx.delete("s1", a.attachment_id)
        self.assertEqual(AttachmentIndex(self.store).list("s1"), [])


# ── LocalFileReader ──────────────────────────────────────────────────────────

class LocalFileReaderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.reader = LocalFileReader()
        self.f = os.path.join(self.tmp, "note.txt")
        with open(self.f, "w") as fh:
            fh.write("hello")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_read(self):
        self.assertEqual(self.reader.read(self.f), b"hello")

    def test_detect_mime(self):
        self.assertTrue(self.reader.detectMime("a.txt").startswith("text/"))
        self.assertEqual(self.reader.detectMime("a.json"), "application/json")

    def test_missing_raises(self):
        with self.assertRaises(FileReadError):
            self.reader.read(os.path.join(self.tmp, "nope.txt"))

    def test_directory_raises(self):
        with self.assertRaises(FileReadError):
            self.reader.read(self.tmp)


# ── PathCompleter files mode ─────────────────────────────────────────────────

class PathCompleterFilesTest(unittest.TestCase):
    def setUp(self):
        self.lister = FakeFileLister({"/proj": [("src", True), ("readme.md", False), ("a.txt", False)]})

    def test_dirs_only_excludes_files(self):
        pc = PathCompleter(self.lister, home_dir="/h", cwd="/proj", dirs_only=True)
        ins = [c.insert for c in pc.complete("/proj/")]
        self.assertIn("/proj/src/", ins)
        self.assertNotIn("/proj/readme.md", ins)

    def test_files_mode_includes_files_no_trailing_sep(self):
        pc = PathCompleter(self.lister, home_dir="/h", cwd="/proj", dirs_only=False)
        ins = [c.insert for c in pc.complete("/proj/")]
        self.assertIn("/proj/src/", ins)        # dir keeps trailing sep
        self.assertIn("/proj/readme.md", ins)   # file: no trailing sep
        self.assertIn("/proj/a.txt", ins)

    def test_files_mode_prefix(self):
        pc = PathCompleter(self.lister, home_dir="/h", cwd="/proj", dirs_only=False)
        ins = [c.insert for c in pc.complete("/proj/a")]
        self.assertEqual(ins, ["/proj/a.txt"])


# ── /file command ────────────────────────────────────────────────────────────

class FileCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._orig = AS.ATTACHMENTS_ROOT
        AS.ATTACHMENTS_ROOT = Path(self.tmp)
        self.store = AttachmentStore()
        self.idx = AttachmentIndex(self.store)
        self.reader = LocalFileReader()
        self.pc = PathCompleter(FakeFileLister({}), home_dir="/h", cwd=self.tmp, dirs_only=False)
        self.reg = CommandRegistry()
        self.reg.registerAll(buildFileCommands(self.reader, self.idx, self.pc))
        # a real file to attach
        self.f = os.path.join(self.tmp, "note.txt")
        with open(self.f, "w") as fh:
            fh.write("hello world")
        self.sid = "s1"

    def tearDown(self):
        AS.ATTACHMENTS_ROOT = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_file_attaches(self):
        o = self.reg.dispatch("/file " + self.f, session_id=self.sid)
        self.assertEqual(o.kind, "result")
        atts = self.idx.list(self.sid)
        self.assertEqual(len(atts), 1)
        self.assertEqual(atts[0].source, SOURCE_FILE_COMMAND)
        self.assertEqual(atts[0].original_path, self.f)
        self.assertEqual(atts[0].filename, "note.txt")
        self.assertEqual(self.idx.loadContent(self.sid, atts[0].attachment_id), b"hello world")

    def test_no_session_errors(self):
        self.assertEqual(self.reg.dispatch("/file " + self.f, session_id=None).kind, "error")

    def test_missing_path_errors(self):
        self.assertEqual(self.reg.dispatch("/file", session_id=self.sid).kind, "error")

    def test_unreadable_errors(self):
        o = self.reg.dispatch("/file " + os.path.join(self.tmp, "nope.txt"), session_id=self.sid)
        self.assertEqual(o.kind, "error")


# ── Positional completion for /file ──────────────────────────────────────────

class FileCompletionTest(unittest.TestCase):
    def setUp(self):
        self.lister = FakeFileLister({"/proj": [("readme.md", False), ("a.txt", False), ("src", True)]})
        self.pc = PathCompleter(self.lister, home_dir="/h", cwd="/proj", dirs_only=False)
        self.reg = CommandRegistry()
        self.reg.registerAll(buildFileCommands(LocalFileReader(), AttachmentIndex(AttachmentStore()), self.pc))

    def test_complete_file_value(self):
        r = self.reg.complete("/file /proj/a")
        self.assertEqual(r.kind, "values")
        self.assertEqual([c.insert for c in r.items], ["/proj/a.txt"])

    def test_complete_file_lists_entries(self):
        r = self.reg.complete("/file /proj/")
        self.assertEqual(r.kind, "values")
        ins = [c.insert for c in r.items]
        self.assertIn("/proj/readme.md", ins)
        self.assertIn("/proj/src/", ins)


# ── ContextBuilder attachment injection ──────────────────────────────────────

class ContextBuilderAttachmentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._orig = AS.ATTACHMENTS_ROOT
        AS.ATTACHMENTS_ROOT = Path(self.tmp)
        self.store = AttachmentStore()
        self.idx = AttachmentIndex(self.store)
        self.cb = ContextBuilder(RuntimeConfig())
        self.cb.setAttachmentService(self.idx)
        self.session = Session(workspace_path=self.tmp)

    def tearDown(self):
        AS.ATTACHMENTS_ROOT = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _presentations(self):
        # Presentations start with "[Attachment id="; the always-on manifest
        # starts with "[Attachments]" - keep them distinct.
        return [m for m in self.cb.build(self.session) if (m.content or "").startswith("[Attachment id=")]

    def test_small_text_inlined(self):
        self.idx.createAttachment(self.session.sessionId, b"hello note", "n.txt", "text/plain", "web_upload")
        self.cb.presentNewAttachments(self.session)
        ps = self._presentations()
        self.assertEqual(len(ps), 1)
        self.assertIn("n.txt", ps[0].content)
        self.assertIn("hello note", ps[0].content)  # inlined

    def test_large_file_metadata_only(self):
        self.idx.createAttachment(self.session.sessionId, b"x" * 20000, "big.txt", "text/plain", "web_upload")
        self.cb.presentNewAttachments(self.session)
        ps = self._presentations()
        self.assertEqual(len(ps), 1)
        self.assertIn("big.txt", ps[0].content)
        self.assertNotIn("xxxxxxxxxx", ps[0].content)  # not inlined (over cap)
        self.assertIn("read_attachment", ps[0].content)  # non-inlined -> hint surfaced

    def test_presented_once_not_reinlined(self):
        # An attachment is presented exactly once; a second call must not append
        # another presentation (so compaction, not re-inlining, bounds context).
        self.idx.createAttachment(self.session.sessionId, b"hi", "n.txt", "text/plain", "web_upload")
        self.cb.presentNewAttachments(self.session)
        self.cb.presentNewAttachments(self.session)
        ps = [m for m in self.session.conversation.getMessages() if (m.content or "").startswith("[Attachment id=")]
        self.assertEqual(len(ps), 1)

    def test_no_attachments_no_presentation(self):
        self.assertEqual(self._presentations(), [])

    def test_manifest_always_present_and_lists_ids(self):
        # The ephemeral [Attachments] manifest is injected every build (even
        # before/without once-only presentation) so the model always knows the
        # attachment ids and how to read them.
        a = self.idx.createAttachment(self.session.sessionId, b"hi", "n.txt", "text/plain", "web_upload")
        msgs = self.cb.build(self.session)
        manifest = [m for m in msgs if (m.content or "").startswith("[Attachments]")]
        self.assertEqual(len(manifest), 1)
        self.assertIn(a.attachment_id, manifest[0].content)
        self.assertIn("read_attachment", manifest[0].content)

    def test_manifest_absent_when_no_attachments(self):
        msgs = self.cb.build(self.session)
        self.assertFalse(any((m.content or "").startswith("[Attachments]") for m in msgs))

    def test_presentation_precedes_user_message(self):
        # presentNewAttachments is called before the user message is appended
        # (AgentRuntime._prepare), so the presentation precedes the question.
        self.idx.createAttachment(self.session.sessionId, b"hi", "n.txt", "text/plain", "web_upload")
        self.cb.presentNewAttachments(self.session)
        self.session.conversation.appendUser("summarize n.txt")
        contents = [m.content or "" for m in self.cb.build(self.session)]
        pidx = next(i for i, c in enumerate(contents) if c.startswith("[Attachment id="))
        uidx = next(i for i, c in enumerate(contents) if c == "summarize n.txt")
        self.assertLess(pidx, uidx)


class ReadAttachmentToolTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._orig = AS.ATTACHMENTS_ROOT
        AS.ATTACHMENTS_ROOT = Path(self.tmp)
        from agent.tools.WorkspaceTools import ReadAttachmentTool
        from agent.tools.ToolCall import ToolCall
        self.ToolCall = ToolCall
        self.idx = AttachmentIndex(AttachmentStore())
        self.tool = ReadAttachmentTool(self.idx)
        self.sid = "s1"

    def tearDown(self):
        AS.ATTACHMENTS_ROOT = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _call(self, aid):
        tc = self.ToolCall(tool_call_id="x", tool_name="read_attachment",
                           arguments={"attachment_id": aid}, session_id=self.sid)
        return self.tool.execute(tc)

    def test_text_attachment_decoded(self):
        a = self.idx.createAttachment(self.sid, b"hello", "n.txt", "text/plain", "web_upload")
        r = self._call(a.attachment_id)
        self.assertIn("hello", r.result)
        self.assertFalse(r.isError)

    def test_binary_attachment_summary(self):
        a = self.idx.createAttachment(self.sid, b"\x00\x01\x02", "b.bin", "application/octet-stream", "web_upload")
        r = self._call(a.attachment_id)
        self.assertIn("binary", r.result)

    def test_not_found(self):
        r = self._call("nope")
        self.assertTrue(r.isError)


class ApprovalSafetyLevelTest(unittest.TestCase):
    def test_approval_driven_by_safety_level(self):
        from agent.approval.ApprovalManager import ApprovalManager
        from agent.tools.ToolDefinition import (
            SAFETY_EXTERNAL_WRITE,
            SAFETY_READ_ONLY,
            SAFETY_WORKSPACE_WRITE,
            SAFETY_SHELL,
        )
        am = ApprovalManager()
        self.assertFalse(am.requiresApproval(SAFETY_READ_ONLY))
        self.assertTrue(am.requiresApproval(SAFETY_WORKSPACE_WRITE))
        self.assertTrue(am.requiresApproval(SAFETY_EXTERNAL_WRITE))
        self.assertTrue(am.requiresApproval(SAFETY_SHELL))


class SessionDeleteCascadeTest(unittest.TestCase):
    def test_delete_calls_cleaners(self):
        from agent.sessions.SessionManager import SessionManager

        class FakeCleaner:
            def __init__(self):
                self.deleted = []

            def deleteForSession(self, sid):
                self.deleted.append(sid)

        sm = SessionManager()
        c1, c2 = FakeCleaner(), FakeCleaner()
        sm.registerSessionCleaner(c1)
        sm.registerSessionCleaner(c2)
        tmp = tempfile.mkdtemp()
        sess = sm.new(tmp, "T")
        sm.delete(sess.sessionId)
        self.assertEqual(c1.deleted, [sess.sessionId])
        self.assertEqual(c2.deleted, [sess.sessionId])


class AttachmentIndexDeleteSessionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._orig = AS.ATTACHMENTS_ROOT
        AS.ATTACHMENTS_ROOT = Path(self.tmp)
        self.idx = AttachmentIndex(AttachmentStore())

    def tearDown(self):
        AS.ATTACHMENTS_ROOT = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_delete_for_session_removes_dir_and_meta(self):
        self.idx.createAttachment("s1", b"hi", "f.txt", "text/plain", "web_upload")
        att_dir = AS.ATTACHMENTS_ROOT / "s1" / "attachments"
        self.assertTrue(att_dir.exists())
        self.idx.deleteForSession("s1")
        self.assertFalse(att_dir.exists())
        self.assertEqual(self.idx.list("s1"), [])


if __name__ == "__main__":
    unittest.main()
