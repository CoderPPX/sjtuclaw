"""Subsequence fuzzy matcher with lightweight scoring.

No external dependencies. Used by CommandRegistry.search() (find commands) and
by command-name completion. A match requires every character of ``query`` to
appear in ``text`` in order (subsequence). Scoring rewards prefix matches and
contiguous runs so the most relevant command ranks first.
"""

from __future__ import annotations


def fuzzyMatch(query: str, text: str) -> int | None:
    """Return a match score (higher is better) or None if no subsequence match.

    Case-insensitive. Empty query matches everything with a small score.
    """
    q = query.lower()
    t = text.lower()
    if not q:
        return 1
    if not t:
        return None

    # Subsequence check + score in one pass.
    score = 0
    qi = 0
    prev_match = -2  # index of previous matched char in t (init so no false contig)
    for ti, ch in enumerate(t):
        if qi < len(q) and ch == q[qi]:
            contiguous = (ti == prev_match + 1)
            prefix = (qi == 0 and ti == 0)
            score += 10
            if contiguous:
                score += 15
            if prefix:
                score += 25
            prev_match = ti
            qi += 1
    if qi != len(q):
        return None
    # Prefer shorter texts (less noise) and earlier full-match completion.
    score += max(0, 30 - len(t))
    return score


def bestMatch(query: str, candidates: list[str]) -> list[tuple[str, int]]:
    """Return (candidate, score) pairs that match, sorted by score desc."""
    scored: list[tuple[str, int]] = []
    for c in candidates:
        s = fuzzyMatch(query, c)
        if s is not None:
            scored.append((c, s))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored
