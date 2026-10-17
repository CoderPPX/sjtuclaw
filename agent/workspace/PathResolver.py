from pathlib import Path


class PathResolverError(Exception):
    """Raised when a path violates workspace restrictions."""
    pass


class PathResolver:
    """Resolves and validates paths against a workspace parameter boundary.

    Prevents directory traversal (..), absolute path escape, and
    symlink escape.
    """

    def __init__(self, workspace_root: Path) -> None:
        self._root: Path = workspace_root.resolve()

    def resolve(self, relative_path: str, *, allow_external: bool = False) -> Path:
        """Resolve against the fixed workspace; this is no OS sandbox."""
        if not relative_path or "\0" in relative_path:
            raise PathResolverError("Path cannot be empty or contain NUL")
        try:
            p = Path(relative_path).expanduser()
            resolved = (self._root / p).resolve()
        except (OSError, RuntimeError, ValueError) as error:
            raise PathResolverError(f"Cannot resolve path: {relative_path}") from error
        if not allow_external and not self.validate(resolved):
            raise PathResolverError(f"Path escapes workspace: {relative_path}")
        return resolved

    def validate(self, path: Path) -> bool:
        """Check if an absolute path is within the workspace."""
        try:
            path.resolve().relative_to(self._root)
            return True
        except ValueError:
            return False
