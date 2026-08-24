"""Tests for the local, read-only Shuiyuan culture lookup Tool."""

from __future__ import annotations

import unittest

from agent.tools.AsyncShuiyuanCultureToolset import (
    buildAsyncShuiyuanCultureToolset,
    readShuiyuanCulture,
)


class ShuiyuanCultureToolTest(unittest.TestCase):
    def test_lookup_returns_matching_excerpt(self) -> None:
        result = readShuiyuanCulture("cy", max_chars=1200)
        self.assertIn("cy", result)
        self.assertLessEqual(len(result), 1200 + len("\n…[culture guide excerpt truncated]"))

    def test_unknown_term_does_not_dump_the_guide(self) -> None:
        result = readShuiyuanCulture("term-that-does-not-exist")
        self.assertIn("No Shuiyuan culture-guide entry matched", result)

    def test_toolset_exposes_one_plain_read_only_tool(self) -> None:
        toolset = buildAsyncShuiyuanCultureToolset()
        self.assertEqual(list(toolset.tools), ["read_shuiyuan_culture"])
        self.assertIn("unfamiliar Shuiyuan", toolset.tools["read_shuiyuan_culture"].description)


if __name__ == "__main__":
    unittest.main()
