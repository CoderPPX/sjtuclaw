"""LocalFilesystemAccessor - the Gateway's concrete filesystem access for path
completion.

This is the ONLY place local filesystem listing happens for the slash-command
path completion. It implements the Runtime's ``DirectoryLister`` Protocol and
returns immediate children as ``(name, is_dir)`` (both dirs and files; the
caller filters). The Runtime's PathCompleter depends on the Protocol, never on
this class, so all FS access stays server-side and the frontend never touches
the filesystem (README §6.5, §8.6).

Read-only and confined to directory entry names: this exposes no file contents
and no write capability, satisfying the §8.6 constraint that the Gateway not
gain new file-mutation/execution ability.
"""

from __future__ import annotations

from agent.UserMessages import LocalizedText

import os

from app.runtime.commands.DirectoryLister import DirectoryLister


class LocalDirectoryLister:
    """Lists immediate children of a directory as (name, is_dir)."""

    def listEntries(self, path: str) -> list[tuple[str, bool]]:
        p = os.path.expanduser(path)
        if not os.path.isdir(p):
            raise FileNotFoundError(LocalizedText('errors.fileNotFound', f"Not a directory: {path}"))
        out: list[tuple[str, bool]] = []
        with os.scandir(p) as it:
            for entry in it:
                try:
                    out.append((entry.name, entry.is_dir()))
                except OSError:
                    # broken symlink / permission issue - skip this entry
                    continue
        return out
