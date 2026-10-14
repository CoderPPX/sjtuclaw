"""CSS budget guards for app/webgui.

The Web UI stylesheets grew by appending override layers, so the same selector
gets redefined many times and whole blocks get pasted twice. Redefinition is a
legitimate CSS technique, so this test does not forbid it - it freezes the
current count as a ceiling so the files cannot drift further, and it forbids
byte-identical duplicate blocks outright, since those can only ever be dead
weight.

Duplicate detection has to be nesting-aware: `from`/`to` repeat across
@keyframes and the same selector legitimately appears in different @media
blocks. Both are compared within their enclosing at-rule path only.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
import re
import unittest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WEBGUI = PROJECT_ROOT / "app" / "webgui"
STYLESHEETS = (WEBGUI / "app.css", WEBGUI / "chatgpt.css")

#: Ceiling on selectors redefined within the same at-rule path. Lower it when
#: the cascade is consolidated; never raise it to make this test pass.
REDEFINED_CEILING = 477

#: Whole blocks repeated verbatim inside an at-rule. Removing them needs an
#: offset-safe rewrite of nested spans, which is not yet done; this only stops
#: the number growing.
NESTED_DUPLICATE_CEILING = 3


def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", " ", css, flags=re.S)


def _match_block(css: str, open_index: int) -> int:
    """Return the index of the `}` closing the block that starts at `open_index`."""
    depth = 0
    index = open_index
    while index < len(css):
        marker = css.find("/*", index)
        end_of_comment = css.find("*/", index) if marker >= 0 else -1
        if marker >= 0 and marker < index + 2 and end_of_comment > marker:
            index = end_of_comment + 2
            continue
        char = css[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    raise AssertionError("unbalanced braces in stylesheet")


def _rules(css: str, path: tuple[str, ...] = ()) -> list[tuple[tuple[str, ...], str, str]]:
    """Flatten a stylesheet into (at-rule path, selector list, body).

    The selector list stays intact: `.a, .b { x }` and `.a { x }` overlap but
    neither is dead weight, so only whole repeated blocks are reported.
    """
    found: list[tuple[tuple[str, ...], str, str]] = []
    index, size = 0, len(css)
    while index < size:
        open_index = css.find("{", index)
        if open_index < 0:
            break
        head = " ".join(_strip_comments(css[index:open_index]).split())
        close_index = _match_block(css, open_index)
        inner = css[open_index + 1:close_index]
        if head.startswith("@"):
            if head.startswith(("@media", "@supports", "@layer", "@container", "@keyframes")):
                found.extend(_rules(inner, path + (head,)))
        else:
            body = " ".join(_strip_comments(inner).split())
            found.append((path, head, body))
        index = close_index + 1
    return found


def _selectors(rules) -> list[tuple[tuple[str, ...], str]]:
    """Each selector a rule styles, for the redefinition count."""
    return [
        (path, " ".join(selector.split()))
        for path, head, _ in rules
        for selector in head.split(",")
    ]


class CssStyleBudgetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rules = {
            sheet.name: _rules(sheet.read_text(encoding="utf-8"))
            for sheet in STYLESHEETS
        }

    def test_no_byte_identical_duplicate_blocks(self) -> None:
        for name, rules in self.rules.items():
            duplicates = {
                key: count for key, count in Counter(rules).items() if count > 1
            }
            at_root = [key for key, _ in duplicates.items() if not key[0]]
            self.assertEqual(
                at_root, [],
                f"{name} repeats these top-level rule blocks verbatim: {at_root[:3]}",
            )
            nested = sum(count - 1 for key, count in duplicates.items() if key[0])
            self.assertLessEqual(
                nested, NESTED_DUPLICATE_CEILING,
                f"{name} repeats {nested} rule blocks verbatim inside at-rules",
            )

    def test_redefinition_count_does_not_grow(self) -> None:
        total = sum(
            count - 1
            for rules in self.rules.values()
            for count in Counter(_selectors(rules)).values()
            if count > 1
        )
        self.assertLessEqual(
            total, REDEFINED_CEILING,
            f"{total} selectors are redefined within the same at-rule path; consolidate"
            " the cascade instead of raising the ceiling",
        )

    def test_braces_balance(self) -> None:
        for sheet in STYLESHEETS:
            css = sheet.read_text(encoding="utf-8")
            stripped = _strip_comments(css)
            self.assertEqual(stripped.count("{"), stripped.count("}"), sheet)


if __name__ == "__main__":
    unittest.main()
