"""Tests for unified file input: /file command, AttachmentService persistence,
LocalFileReader, PathCompleter files mode, positional completion, and
ContextBuilder attachment injection (the 'attachments reach the LLM' fix)."""

from __future__ import annotations

import os
import shutil
import sys
import threading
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
from app.runtime.commands.CommandRegistry import CommandRegistry  # noqa: E402
from app.runtime.commands.Completer import PathCompleter  # noqa: E402
from app.runtime.commands.FileCommands import buildFileCommands  # noqa: E402
from gateway.AttachmentStore import AttachmentIndex, AttachmentStore, AttachmentStoreError  # noqa: E402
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

    def test_original_filename_is_metadata_and_legacy_files_still_load(self) -> None:
        attachment = self.idx.createAttachment("s1", b"content", "../../display.html", "text/html", "web_upload")
        path = self.store.getPath("s1", attachment.attachment_id)
        self.assertEqual(path.name, attachment.attachment_id)
        self.assertEqual(self.idx.get("s1", attachment.attachment_id).filename, "../../display.html")
        legacy = path.with_name(attachment.attachment_id + "_old.txt")
        path.rename(legacy)
        self.assertEqual(self.idx.loadContent("s1", attachment.attachment_id), b"content")
        self.idx.delete("s1", attachment.attachment_id)
        self.assertFalse(legacy.exists())

    def test_storage_ids_and_symlinks_cannot_escape_root(self) -> None:
        for owner in ("../outside", "/tmp/outside", "..\\outside", "C:\\outside", "", ".", ".."):
            with self.subTest(owner=owner), self.assertRaises(AttachmentStoreError):
                self.idx.createAttachment(owner, b"bad", "x", "text/plain", "web_upload")
        with tempfile.TemporaryDirectory() as external:
            outside = Path(external)
            try:
                (Path(self.tmp) / "escaped").symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks are unavailable")
            with self.assertRaises(AttachmentStoreError):
                self.idx.createAttachment("escaped", b"bad", "x", "text/plain", "web_upload")
            self.assertEqual(list(outside.iterdir()), [])
            attachment = self.idx.createAttachment("s1", b"safe", "x.txt", "text/plain", "web_upload")
            path = self.store.getPath("s1", attachment.attachment_id)
            path.unlink()
            victim = outside / "victim.txt"
            victim.write_bytes(b"private")
            path.symlink_to(victim)
            with self.assertRaises(AttachmentStoreError):
                self.idx.loadContent("s1", attachment.attachment_id)
            with self.assertRaises(AttachmentStoreError):
                self.store.delete("s1", attachment.attachment_id)
            self.assertEqual(victim.read_bytes(), b"private")

    def test_symlinked_index_cannot_be_read_or_overwritten(self) -> None:
        self.idx.createAttachment("s1", b"safe", "x.txt", "text/plain", "web_upload")
        index = Path(self.tmp) / "s1" / "attachments" / "index.json"
        with tempfile.TemporaryDirectory() as external:
            victim = Path(external) / "victim.json"
            victim.write_text("[]", encoding="utf-8")
            index.unlink()
            try:
                index.symlink_to(victim)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks are unavailable")
            with self.assertRaises(AttachmentStoreError):
                self.idx.list("s1")
            self.assertEqual(victim.read_text(encoding="utf-8"), "[]")


class ConcurrentAttachmentWritersTest(unittest.TestCase):
    """The desktop app and a second webserver share one attachments directory."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._orig = AS.ATTACHMENTS_ROOT
        AS.ATTACHMENTS_ROOT = Path(self.tmp)
        self.store = AttachmentStore()

    def tearDown(self):
        AS.ATTACHMENTS_ROOT = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_each_writer_still_sees_the_others_uploads(self) -> None:
        here = AttachmentIndex(self.store)
        peer = AttachmentIndex(self.store)
        mine = here.createAttachment("s1", b"one", "one.txt", "text/plain", "web_upload")
        theirs = peer.createAttachment("s1", b"two", "two.txt", "text/plain", "web_upload")
        # The peer wrote last; its snapshot must not have dropped our entry.
        self.assertEqual(
            sorted(a.filename for a in here.list("s1")), ["one.txt", "two.txt"])
        self.assertEqual(
            sorted(a.filename for a in AttachmentIndex(self.store).list("s1")),
            ["one.txt", "two.txt"])
        self.assertEqual(here.loadContent("s1", mine.attachment_id), b"one")
        self.assertEqual(here.loadContent("s1", theirs.attachment_id), b"two")

    def test_deleting_one_upload_leaves_the_peers_alone(self) -> None:
        here = AttachmentIndex(self.store)
        peer = AttachmentIndex(self.store)
        mine = here.createAttachment("s1", b"one", "one.txt", "text/plain", "web_upload")
        theirs = peer.createAttachment("s1", b"two", "two.txt", "text/plain", "web_upload")
        here.delete("s1", mine.attachment_id)
        remaining = AttachmentIndex(self.store).list("s1")
        self.assertEqual([a.filename for a in remaining], ["two.txt"])
        self.assertEqual(peer.loadContent("s1", theirs.attachment_id), b"two")

    def test_parallel_uploads_all_land(self) -> None:
        indexes = [AttachmentIndex(self.store) for _ in range(4)]
        errors: list[BaseException] = []

        def upload(worker: int, batch: int) -> None:
            try:
                for index in range(batch):
                    indexes[worker % len(indexes)].createAttachment(
                        "s1", b"x", f"w{worker}-{index}.txt", "text/plain", "web_upload")
            except BaseException as error:  # noqa: BLE001 - surfaced below
                errors.append(error)

        threads = [threading.Thread(target=upload, args=(worker, 6))
                   for worker in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(AttachmentIndex(self.store).list("s1")), 24)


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
