"""LocalFilesystemAccessor - the Gateway's concrete filesystem access for path
completion.

This is the ONLY place local filesystem listing happens for the slash-command
path completion. It implements the Runtime's ``DirectoryLister`` Protocol and
returns immediate child directory names only (files excluded). The Runtime's
PathCompleter depends on the Protocol, never on this class, so all FS access
stays server-side and the frontend never touches the filesystem (README §6.5,
§8.6).

Read-only and confined to directory basenames: this exposes no file contents
and no write capability, satisfying the §8.6 constraint that the Gateway not
gain new file-mutation/execution ability.
"""

from __future__ import annotations

import os

from app.runtime.commands.DirectoryLister import DirectoryLister


class LocalDirectoryLister:
    """Lists immediate child directory basenames under ``path`` (dirs only)."""

    def listDirectories(self, path: str) -> list[str]:
        # Expand ~ so completion can be re-driven through the same accessor if
        # ever needed; callers normally pre-expand via PathCompleter.
        p = os.path.expanduser(path)
        if not os.path.isdir(p):
            raise FileNotFoundError(f"Not a directory: {path}")
        names: list[str] = []
        with os.scandir(p) as it:
            for entry in it:
                try:
                    if entry.is_dir():
                        names.append(entry.name)
                except OSError:
                    # broken symlink / permission issue - skip this entry
                    continue
        return names
