"""CommandRegistry tests: register/search/complete/dispatch for the /session family."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.runtime.commands.CommandRegistry import CommandRegistry  # noqa: E402
from app.runtime.commands.Completer import PathCompleter  # noqa: E402
from app.runtime.commands.SessionCommands import buildSessionCommands  # noqa: E402


class FakeLister:
    def __init__(self, mapping):
        self.mapping = {k.rstrip("/") or "/": list(v) for k, v in mapping.items()}

    def listEntries(self, path):
        key = path.rstrip("/") or "/"
        if key not in self.mapping:
            raise FileNotFoundError(path)
        return [(name, True) for name in self.mapping[key]]


def _labels(r):
    return [i.label for i in r.items]


def _inserts(r):
    return [i.insert for i in r.items]


class CommandRegistryTest(unittest.TestCase):
    def setUp(self):
        self.lister = FakeLister({"/home/u": ["Documents", "Downloads"], "/": ["tmp"]})
        self.pc = PathCompleter(self.lister, home_dir="/home/u", cwd="/")
        self.reg = CommandRegistry()
        self.reg.registerAll(buildSessionCommands(self.pc))

    # ── list / search ───────────────────────────────────────────────────
    def test_list_all_five(self):
        names = [c.name for c in self.reg.listCommands()]
        self.assertEqual(set(names), {"session new", "session list",
                                      "session switch", "session rename", "session delete"})

    def test_search_empty_returns_all(self):
        self.assertEqual(len(self.reg.search("")), 5)

    def test_search_fuzzy(self):
        names = [c.name for c in self.reg.search("ses")]
        self.assertIn("session new", names)
        self.assertIn("session list", names)
        # all results contain a fuzzy match for "ses"
        self.assertTrue(all("session" in n for n in names))

    # ── complete ────────────────────────────────────────────────────────
    def test_complete_slash_lists_commands(self):
        r = self.reg.complete("/")
        labels = _labels(r)
        self.assertIn("session new", labels)
        self.assertEqual(r.replace_from, 1)

    def test_complete_command_prefix(self):
        r = self.reg.complete("/ses")
        self.assertIn("session new", _labels(r))

    def test_complete_subcommand(self):
        r = self.reg.complete("/session n")
        self.assertIn("new ", _inserts(r))

    def test_complete_flag_name(self):
        r = self.reg.complete("/session new --wo")
        self.assertEqual(r.kind, "commands")
        self.assertIn("--workspace ", _inserts(r))

    def test_complete_workspace_path_value(self):
        r = self.reg.complete("/session new --workspace /tm")
        self.assertEqual(r.kind, "values")
        self.assertIn("/tmp/", _inserts(r))

    def test_complete_workspace_equals_form(self):
        # --workspace=/tm should complete the value too (parity with the space form)
        r = self.reg.complete("/session new --workspace=/tm")
        self.assertEqual(r.kind, "values")
        self.assertIn("/tmp/", _inserts(r))

    def test_complete_after_equals_form_suggests_other_flags(self):
        # --name=foo is a complete pair; trailing space must suggest --workspace
        # (not 'none'), and --name must be excluded (normalized from --name=foo).
        r = self.reg.complete("/session new --name=foo ")
        self.assertEqual(r.kind, "commands")
        labels = [i.label for i in r.items]
        self.assertIn("--workspace", labels)
        self.assertNotIn("--name", labels)

    def test_complete_workspace_tilde(self):
        r = self.reg.complete("/session new --workspace ~/Do")
        self.assertEqual(r.kind, "values")
        ins = _inserts(r)
        self.assertIn("~/Documents/", ins)
        self.assertIn("~/Downloads/", ins)

    def test_complete_new_token_suggests_flags(self):
        r = self.reg.complete("/session new ")
        self.assertEqual(r.kind, "commands")
        labels = _labels(r)
        self.assertIn("--workspace", labels)
        self.assertIn("--name", labels)

    def test_complete_none_for_non_command(self):
        r = self.reg.complete("hello")
        self.assertEqual(r.kind, "none")

    # ── dispatch ────────────────────────────────────────────────────────
    def test_dispatch_session_new_no_args(self):
        o = self.reg.dispatch("/session new")
        self.assertEqual(o.kind, "intent")
        self.assertEqual(o.intent.kind, "create_session")
        self.assertIsNone(o.intent.workspace)
        self.assertIsNone(o.intent.name)

    def test_dispatch_session_new_with_args(self):
        o = self.reg.dispatch("/session new --workspace /tmp --name t")
        self.assertEqual(o.intent.kind, "create_session")
        self.assertEqual(o.intent.workspace, "/tmp")
        self.assertEqual(o.intent.name, "t")

    def test_dispatch_session_list(self):
        o = self.reg.dispatch("/session list", session_id="current-id")
        self.assertEqual(o.intent.kind, "list_sessions")
        self.assertEqual(o.intent.current_session_id, "current-id")

    def test_dispatch_session_switch(self):
        o = self.reg.dispatch('/session switch "Research Session"')
        self.assertEqual(o.intent.kind, "switch_session")
        self.assertEqual(o.intent.selector, "Research Session")
        self.assertFalse(o.intent.by_id)

    def test_dispatch_session_switch_by_id(self):
        o = self.reg.dispatch("/session switch --id abc123")
        self.assertEqual(o.intent.kind, "switch_session")
        self.assertEqual(o.intent.selector, "abc123")
        self.assertTrue(o.intent.by_id)

    def test_dispatch_session_rename_quoted(self):
        # /session rename <new-name> renames the CURRENT session (session_id
        # comes from the caller, not a positional arg).
        o = self.reg.dispatch('/session rename "My Title"', session_id="abc123")
        self.assertEqual(o.intent.kind, "rename_session")
        self.assertEqual(o.intent.session_id, "abc123")
        self.assertEqual(o.intent.title, "My Title")

    def test_dispatch_session_delete(self):
        o = self.reg.dispatch('/session delete "Research Session"')
        self.assertEqual(o.intent.kind, "delete_session")
        self.assertEqual(o.intent.selector, "Research Session")
        self.assertFalse(o.intent.by_id)

    def test_dispatch_session_delete_by_id(self):
        o = self.reg.dispatch("/session delete --id abc123")
        self.assertEqual(o.intent.kind, "delete_session")
        self.assertEqual(o.intent.selector, "abc123")
        self.assertTrue(o.intent.by_id)

    def test_dispatch_session_selector_rejects_name_and_id(self):
        switch = self.reg.dispatch("/session switch Name --id abc123")
        delete = self.reg.dispatch("/session delete Name --id abc123")
        self.assertEqual(switch.kind, "error")
        self.assertEqual(delete.kind, "error")

    def test_dispatch_incomplete_command(self):
        o = self.reg.dispatch("/session")
        self.assertEqual(o.kind, "error")
        self.assertIn("Incomplete", o.message)

    def test_dispatch_unknown_command(self):
        o = self.reg.dispatch("/foobar")
        self.assertEqual(o.kind, "error")

    def test_dispatch_missing_positional(self):
        o = self.reg.dispatch("/session switch")
        self.assertEqual(o.kind, "error")
        self.assertIn("Usage", o.message)

    def test_dispatch_unknown_flag(self):
        o = self.reg.dispatch("/session new --bogus x")
        self.assertEqual(o.kind, "error")

    def test_dispatch_not_a_command(self):
        o = self.reg.dispatch("hello world")
        self.assertEqual(o.kind, "error")


if __name__ == "__main__":
    unittest.main()
