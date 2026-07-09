"""Abstract filesystem accessor for path completion.

The Runtime's PathCompleter depends on this Protocol, never on ``os``/``pathlib``
directly. The concrete implementation (``LocalDirectoryLister``) lives in the
Gateway layer - so all local filesystem access stays server-side and the
Runtime remains free of filesystem imports (README §6.5, §8.6: the frontend
must not bypass the Gateway for filesystem access).
"""

from __future__ import annotations

from typing import Protocol


class DirectoryLister(Protocol):
    """Lists immediate children of a directory as ``(name, is_dir)`` tuples.

    Implementations must:
    - return BOTH directories and files (the caller filters),
    - raise ``FileNotFoundError``/``NotADirectoryError`` (or similar) when the
      path does not exist or is not a directory,
    - return basenames, not full paths.
    """

    def listEntries(self, path: str) -> list[tuple[str, bool]]:
        ...
