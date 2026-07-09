"""Command parser tests: tokenizer, command matching, argument parsing."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.runtime.commands.CommandParser import (  # noqa: E402
    buildParsed, isPrefixOfCommand, matchCommand, parseArguments, tokenize,
)
from app.runtime.commands.SlashCommand import SlashCommand  # noqa: E402


def _cmd(name, flags=None):
    return SlashCommand(name=name, description="", params=flags or [], resolve=lambda p: None)


class TokenizeTest(unittest.TestCase):
    def test_basic(self):
        self.assertEqual([t.text for t in tokenize("session new --workspace /tmp")],
                         ["session", "new", "--workspace", "/tmp"])

    def test_double_quotes_group(self):
        self.assertEqual([t.text for t in tokenize('rename abc "My Title"')],
                         ["rename", "abc", "My Title"])

    def test_single_quotes_group(self):
        self.assertEqual([t.text for t in tokenize("rename abc 'My Title'")],
                         ["rename", "abc", "My Title"])

    def test_backslash_literal_windows_path(self):
        # Backslash must survive (not be treated as an escape).
        self.assertEqual([t.text for t in tokenize(r"--workspace C:\Users\me\proj")],
                         ["--workspace", r"C:\Users\me\proj"])

    def test_quoted_windows_path(self):
        self.assertEqual([t.text for t in tokenize(r'--workspace "C:\Users\me"')],
                         ["--workspace", r"C:\Users\me"])

    def test_flag_equals(self):
        self.assertEqual([t.text for t in tokenize("--workspace=/tmp --name=t")],
                         ["--workspace=/tmp", "--name=t"])

    def test_positions(self):
        toks = tokenize("session new")
        self.assertEqual(toks[0].start, 0)
        self.assertEqual(toks[0].end, 7)
        self.assertEqual(toks[1].start, 8)


class MatchCommandTest(unittest.TestCase):
    def setUp(self):
        self.cmds = [_cmd("session new"), _cmd("session list"), _cmd("memory add")]

    def test_longest_prefix(self):
        self.assertEqual(matchCommand(["session", "new"], self.cmds).name, "session new")
        self.assertEqual(matchCommand(["session", "list"], self.cmds).name, "session list")

    def test_no_match_when_incomplete(self):
        self.assertIsNone(matchCommand(["session"], self.cmds))
        self.assertIsNone(matchCommand(["unknown"], self.cmds))

    def test_is_prefix_of_command(self):
        prefixes = isPrefixOfCommand(["session"], self.cmds)
        self.assertEqual({c.name for c in prefixes}, {"session new", "session list"})


class ParseArgumentsTest(unittest.TestCase):
    def test_flag_value_and_positional(self):
        cmd = _cmd("session new", [])
        from app.runtime.commands.CommandModels import CommandParam
        cmd = SlashCommand("session new", "", [
            CommandParam(name="workspace", flag="--workspace"),
            CommandParam(name="name", flag="--name"),
        ], resolve=lambda p: None)
        args, positional = parseArguments(cmd, ["--workspace", "/tmp", "--name=t", "extra"])
        self.assertEqual(args, {"workspace": "/tmp", "name": "t"})
        self.assertEqual(positional, ["extra"])

    def test_unknown_flag_raises(self):
        from app.runtime.commands.CommandModels import CommandParam
        cmd = SlashCommand("session new", "", [CommandParam(name="workspace", flag="--workspace")], resolve=lambda p: None)
        with self.assertRaises(ValueError):
            parseArguments(cmd, ["--bogus", "x"])

    def test_flag_missing_value_raises(self):
        from app.runtime.commands.CommandModels import CommandParam
        cmd = SlashCommand("session new", "", [CommandParam(name="workspace", flag="--workspace")], resolve=lambda p: None)
        with self.assertRaises(ValueError):
            parseArguments(cmd, ["--workspace"])


class BuildParsedTest(unittest.TestCase):
    def test_build_parsed(self):
        from app.runtime.commands.CommandModels import CommandParam
        cmd = SlashCommand("session new", "", [CommandParam(name="workspace", flag="--workspace")], resolve=lambda p: None)
        parsed = buildParsed(cmd, ["session", "new", "--workspace", "/tmp"])
        self.assertEqual(parsed.args, {"workspace": "/tmp"})
        self.assertEqual(parsed.positional, [])


if __name__ == "__main__":
    unittest.main()
