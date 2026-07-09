"""PathCompleter tests: ~ expansion, prefix filter, absolute/relative, dirs."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.runtime.commands.Completer import PathCompleter  # noqa: E402


class FakeLister:
    """In-memory directory tree. keys are normalized (rstrip '/'); empty -> '/'."""

    def __init__(self, mapping: dict[str, list[str]]) -> None:
        self.mapping = {k.rstrip("/") or "/": list(v) for k, v in mapping.items()}

    def listEntries(self, path: str) -> list[tuple[str, bool]]:
        key = path.rstrip("/") or "/"
        if key not in self.mapping:
            raise FileNotFoundError(path)
        # Test mappings are directories; treat every entry as a dir.
        return [(name, True) for name in self.mapping[key]]


def _inserts(items):
    return [c.insert for c in items]


class PathCompleterTest(unittest.TestCase):
    def setUp(self):
        self.lister = FakeLister({
            "/home/user": ["Documents", "Downloads", "projects"],
            "/home/user/projects": ["alpha", "beta"],
            "/": ["tmp", "home", "etc"],
            "/cwd": ["work"],
        })
        self.pc = PathCompleter(self.lister, home_dir="/home/user", cwd="/cwd")

    def test_tilde_partial(self):
        # ~/Do -> ~/Documents, ~/Downloads
        ins = _inserts(self.pc.complete("~/Do"))
        self.assertIn("~/Documents/", ins)
        self.assertIn("~/Downloads/", ins)
        self.assertNotIn("~/projects/", ins)

    def test_tilde_lists_home(self):
        ins = _inserts(self.pc.complete("~/"))
        self.assertIn("~/Documents/", ins)
        self.assertIn("~/projects/", ins)

    def test_empty_suggests_home_as_tilde(self):
        ins = _inserts(self.pc.complete(""))
        self.assertIn("~/Documents/", ins)

    def test_tilde_subdir(self):
        ins = _inserts(self.pc.complete("~/projects/a"))
        self.assertEqual(ins, ["~/projects/alpha/"])

    def test_tilde_user_not_supported(self):
        # ~user cannot be expanded without a passwd lookup -> no completions
        self.assertEqual(self.pc.complete("~bob"), [])

    def test_absolute(self):
        ins = _inserts(self.pc.complete("/tm"))
        self.assertEqual(ins, ["/tmp/"])

    def test_absolute_lists_root(self):
        ins = _inserts(self.pc.complete("/"))
        self.assertIn("/home/", ins)
        self.assertIn("/tmp/", ins)

    def test_relative(self):
        ins = _inserts(self.pc.complete("wo"))
        self.assertEqual(ins, ["work/"])

    def test_relative_subdir_prefix(self):
        # cwd has only "work"; completing "w" inside cwd
        ins = _inserts(self.pc.complete("w"))
        self.assertEqual(ins, ["work/"])

    def test_no_match_prefix(self):
        self.assertEqual(self.pc.complete("~/zzz"), [])

    def test_nonexistent_parent(self):
        # parent dir does not exist -> no completions (no raise)
        self.assertEqual(self.pc.complete("/nope/xyz"), [])

    def test_dir_only_is_listers_job(self):
        # PathCompleter trusts the lister; the LocalDirectoryLister test covers
        # file exclusion. Here every lister entry is treated as a directory.
        ins = _inserts(self.pc.complete("~/D"))
        self.assertIn("~/Documents/", ins)
        self.assertIn("~/Downloads/", ins)

    def test_windows_backslash_resolve(self):
        # sep selection + Windows-drive detection (no real FS needed)
        pc = PathCompleter(FakeLister({}), home_dir="C:\\Users", cwd="C:\\cwd")
        res = pc._resolve("C:\\Users\\m")
        self.assertIsNotNone(res)
        _, name, _, sep = res
        self.assertEqual(sep, "\\")
        self.assertEqual(name, "m")

    def test_windows_backslash_complete(self):
        pc = PathCompleter(FakeLister({"C:\\Users\\": ["mary", "mark"]}),
                           home_dir="C:\\Users", cwd="C:\\cwd")
        ins = sorted(_inserts(pc.complete("C:\\Users\\ma")))
        self.assertEqual(ins, ["C:\\Users\\mark\\", "C:\\Users\\mary\\"])


if __name__ == "__main__":
    unittest.main()
