"""Value completers for command parameters.

``PathCompleter`` implements workspace path completion (Task 3). It is pure
logic: ``~``/relative/absolute handling, prefix filtering, OS-separator
awareness, and directory-only results. All actual filesystem listing is
delegated to the injected ``DirectoryLister`` (provided by the Gateway), so the
Runtime never imports ``os``/``pathlib`` and the frontend never touches the
filesystem (README §6.5, §8.6).

PathCompleter is intentionally FS-wide: at session-creation time no workspace
is bound yet, so completion must roam the real filesystem. In-session tool
paths remain sandboxed by PathResolver - do not try to sandbox creation-time
completion.
"""

from __future__ import annotations

from app.runtime.commands.CommandModels import Completion, Completer
from app.runtime.commands.DirectoryLister import DirectoryLister


class SessionNameCompleter:
    """Completes session titles for ``/session switch <name>``.

    Lists in-memory sessions (all are loaded at startup) whose title matches
    the partial, prefix-insensitive. The short id is shown as detail so the
    user can disambiguate duplicate names.
    """

    def __init__(self, session_manager) -> None:
        self._sm = session_manager

    def complete(self, partial: str) -> list[Completion]:
        out: list[Completion] = []
        p = (partial or "").lower()
        try:
            sessions = self._sm.list()
        except Exception:
            return out
        for s in sessions:
            title = s.title or ""
            if title.lower().startswith(p):
                out.append(Completion(label=title, insert=title, detail=s.session_id[:8]))
        return out


def _splitRel(text: str) -> tuple[str, str]:
    """Split ``text`` into (dir_part_with_trailing_sep, name).

    Considers both ``/`` and ``\\`` as separators. If there is no separator,
    dir_part is "" and name is the whole text.
    """
    last = max(text.rfind("/"), text.rfind("\\"))
    if last == -1:
        return ("", text)
    return (text[: last + 1], text[last + 1 :])


def _isWindowsAbsolute(text: str) -> bool:
    return len(text) >= 2 and text[1] == ":" and text[0].isalpha()


class PathCompleter:
    """Completes directory paths for a ``--workspace``-style parameter."""

    def __init__(
        self,
        lister: DirectoryLister,
        home_dir: str = "",
        cwd: str = "",
        dirs_only: bool = True,
    ) -> None:
        self._lister = lister
        self._home = home_dir
        self._cwd = cwd
        # dirs_only=True for workspace selection (directories only); False for
        # /file (complete files too). Files get no trailing separator.
        self._dirs_only = dirs_only

    def complete(self, partial: str) -> list[Completion]:
        resolved = self._resolve(partial)
        if resolved is None:
            return []
        list_dir, prefix, display_prefix, sep = resolved
        try:
            entries = self._lister.listEntries(list_dir)
        except (OSError, ValueError):
            # Path being typed; parent not (yet) a directory - no completions.
            return []
        matches = [(n, isd) for (n, isd) in entries if n.lower().startswith(prefix.lower())]
        if self._dirs_only:
            matches = [(n, isd) for (n, isd) in matches if isd]
        # Directories first, then alphabetical (case-insensitive).
        matches.sort(key=lambda x: (not x[1], x[0].lower()))
        out: list[Completion] = []
        for name, is_dir in matches:
            suffix = sep if is_dir else ""
            insert = display_prefix + name + suffix
            detail = (list_dir.rstrip("/\\") + sep + name) if not display_prefix.startswith("~") else ""
            out.append(Completion(label=name + suffix, insert=insert, detail=detail))
        return out

    def _resolve(self, partial: str) -> tuple[str, str, str, str] | None:
        """Return (list_dir, name_prefix, display_prefix, sep) or None.

        ``display_prefix`` is what the popup prepends to a child name to rebuild
        the user's typed form (preserving ``~``, relative, or absolute style).
        """
        if partial == "":
            base = self._home or self._cwd
            display = "~/" if self._home else ""
            return (base, "", display, "/")

        sep = "\\" if "\\" in partial else "/"

        # ── Tilde: ~ and ~/... (not ~user - needs passwd lookup) ──────────
        if partial[0] == "~":
            rest = partial[1:]
            if rest == "" or rest[0] in "/\\":
                if not self._home:
                    return None
                rel = rest.lstrip("/\\")
                dir_part, name = _splitRel(rel)
                list_dir = (self._home.rstrip("/\\") + sep + dir_part.rstrip("/\\")) if dir_part else self._home
                display_prefix = "~" + sep + dir_part
                return (list_dir, name, display_prefix, sep)
            return None  # ~user: cannot expand without a passwd lookup

        # ── Absolute: /x, \x, C:\x, C:/x ───────────────────────────────────
        if partial[0] in "/\\" or _isWindowsAbsolute(partial):
            dir_part, name = _splitRel(partial)
            list_dir = dir_part if dir_part else (sep if partial[0] in "/\\" else partial[:2] + sep)
            return (list_dir, name, dir_part, sep)

        # ── Relative: resolve against cwd ─────────────────────────────────
        dir_part, name = _splitRel(partial)
        if not self._cwd:
            return None
        list_dir = (self._cwd.rstrip("/\\") + sep + dir_part.rstrip("/\\")) if dir_part else self._cwd
        return (list_dir, name, dir_part, sep)
