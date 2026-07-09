"""LocalDirectoryLister tests: real filesystem, dirs only."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from gateway.LocalFilesystemAccessor import LocalDirectoryLister  # noqa: E402


class LocalDirectoryListerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sjtuclaw_fs_")
        # Create: dirA/, dirB/, a_file.txt, dirA/inner/
        os.makedirs(os.path.join(self.tmp, "dirA", "inner"))
        os.makedirs(os.path.join(self.tmp, "dirB"))
        with open(os.path.join(self.tmp, "a_file.txt"), "w") as f:
            f.write("x")
        self.lister = LocalDirectoryLister()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_lists_only_directories(self):
        names = set(self.lister.listDirectories(self.tmp))
        self.assertEqual(names, {"dirA", "dirB"})

    def test_excludes_files(self):
        names = self.lister.listDirectories(self.tmp)
        self.assertNotIn("a_file.txt", names)

    def test_nested(self):
        names = set(self.lister.listDirectories(os.path.join(self.tmp, "dirA")))
        self.assertEqual(names, {"inner"})

    def test_nonexistent_raises(self):
        with self.assertRaises(OSError):
            self.lister.listDirectories(os.path.join(self.tmp, "does_not_exist"))

    def test_file_not_directory_raises(self):
        with self.assertRaises(OSError):
            self.lister.listDirectories(os.path.join(self.tmp, "a_file.txt"))

    def test_expands_tilde_does_not_raise(self):
        # home always exists; just ensure it returns a list (possibly empty)
        names = self.lister.listDirectories("~")
        self.assertIsInstance(names, list)


if __name__ == "__main__":
    unittest.main()
