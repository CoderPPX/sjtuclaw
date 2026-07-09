"""Fuzzy matcher tests (subsequence + scoring)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.runtime.commands.FuzzyMatcher import bestMatch, fuzzyMatch  # noqa: E402


class FuzzyMatchTest(unittest.TestCase):
    def test_subsequence_match(self):
        self.assertIsNotNone(fuzzyMatch("ses", "session new"))
        self.assertIsNotNone(fuzzyMatch("sn", "session new"))

    def test_no_match(self):
        self.assertIsNone(fuzzyMatch("xyz", "session new"))
        self.assertIsNone(fuzzyMatch("new", ""))

    def test_empty_query_matches_all(self):
        self.assertIsNotNone(fuzzyMatch("", "anything"))

    def test_case_insensitive(self):
        self.assertIsNotNone(fuzzyMatch("SES", "session"))
        self.assertIsNotNone(fuzzyMatch("doc", "Documents"))

    def test_prefix_beats_non_prefix(self):
        # "session" as a prefix of "session new" should outscore a non-prefix match.
        pref = fuzzyMatch("ses", "session")
        nonpref = fuzzyMatch("ses", "extra session")
        self.assertGreater(pref, nonpref)

    def test_contiguous_beats_scattered(self):
        contig = fuzzyMatch("new", "new")  # exact/contiguous
        scattered = fuzzyMatch("new", "n - e - w spaced")
        self.assertGreater(contig, scattered)

    def test_best_match_ordering(self):
        ranked = bestMatch("ses", ["session new", "session list", "memory", "switch"])
        names = [c for c, _ in ranked]
        self.assertIn("session new", names)
        self.assertIn("session list", names)
        self.assertNotIn("memory", names)
        # both session commands rank above any non-match; order by score desc
        self.assertEqual(names[0:2], ["session new", "session list"])


if __name__ == "__main__":
    unittest.main()
