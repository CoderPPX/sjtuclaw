"""Create only mandatory, non-secret first-run files without replacing user data."""
from __future__ import annotations

import os
from pathlib import Path

from agent.persistence import atomicWriteText, jsonFileLock

_EXAMPLES = Path(__file__).resolve().parents[2] / "config"


def ensureDefaultConfigs(config_dir: Path = Path("config")) -> None:
    """Copy personality/runtime defaults once; never infer integration settings."""
    for name, example in (("runtime.json", "runtime.example.json"), ("soul.md", "soul.example.md")):
        destination = config_dir / name
        # lexists also preserves broken symlinks: existing invalid files are
        # diagnosed by their loader, not replaced with a default.
        if os.path.lexists(destination):
            continue
        contents = (_EXAMPLES / example).read_text(encoding="utf-8")
        with jsonFileLock(destination):
            if not os.path.lexists(destination):
                atomicWriteText(destination, contents)
