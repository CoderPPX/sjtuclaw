#!/usr/bin/env python3
"""Download the IBM Plex latin-subset woff2 files used by the WebGUI and emit a
local @font-face stylesheet.

Replaces the Google Fonts CDN <link> (slow, and ``fonts.gstatic.com`` is
unreachable from some networks) with self-hosted fonts. The woff2 files are
pulled from jsDelivr's ``@fontsource`` packages (also a CDN, but reachable
here); after this one-time fetch they live in the repo and load locally.

Only the ``latin`` subset is fetched: the UI is English text, and CJK / symbol
glyphs already fall back to system fonts via the CSS font-family stack
(``"IBM Plex Sans", -apple-system, sans-serif``).

Usage:
    python3 scripts/fetch-fonts.py

Writes ``app/webgui/fonts/*.woff2`` and ``app/webgui/fonts.css``.
"""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

# (npm package, CSS font-family, weight, style) for every face the UI uses.
# Mirrors the original Google Fonts link's weight list.
FONTS: list[tuple[str, str, str, str]] = [
    ("ibm-plex-sans", "IBM Plex Sans", "400", "normal"),
    ("ibm-plex-sans", "IBM Plex Sans", "500", "normal"),
    ("ibm-plex-sans", "IBM Plex Sans", "600", "normal"),
    ("ibm-plex-sans", "IBM Plex Sans", "700", "normal"),
    ("ibm-plex-mono", "IBM Plex Mono", "400", "normal"),
    ("ibm-plex-mono", "IBM Plex Mono", "500", "normal"),
    ("ibm-plex-mono", "IBM Plex Mono", "600", "normal"),
    ("ibm-plex-serif", "IBM Plex Serif", "400", "normal"),
    ("ibm-plex-serif", "IBM Plex Serif", "500", "normal"),
    ("ibm-plex-serif", "IBM Plex Serif", "600", "normal"),
    ("ibm-plex-serif", "IBM Plex Serif", "400", "italic"),
]

BASE = "https://cdn.jsdelivr.net/npm/@fontsource/{pkg}/files/{pkg}-latin-{weight}-{style}.woff2"
ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "app" / "webgui" / "fonts"
OUT_CSS = ROOT / "app" / "webgui" / "fonts.css"


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "sjtuclaw/fetch-fonts"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    faces: list[str] = []
    for pkg, family, weight, style in FONTS:
        url = BASE.format(pkg=pkg, weight=weight, style=style)
        fname = f"{pkg}-latin-{weight}-{style}.woff2"
        (OUT_DIR / fname).write_bytes(fetch(url))
        faces.append(
            "@font-face {\n"
            f"  font-family: '{family}';\n"
            f"  font-style: {style};\n"
            f"  font-weight: {weight};\n"
            "  font-display: swap;\n"
            f"  src: url(./fonts/{fname}) format('woff2');\n"
            "}"
        )
        print(f"  {fname}")
    OUT_CSS.write_text("\n".join(faces) + "\n", encoding="utf-8")
    print(f"wrote app/webgui/fonts.css ({len(faces)} faces)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
