from pathlib import Path


class PathResolverError(Exception):
    """Raised when a path violates workspace restrictions."""
    pass


class PathResolver:
    """Resolves and validates paths within a workspace sandbox.

    Prevents directory traversal (..), absolute path escape, and
    symlink escape.
    """

    def __init__(self, workspace_root: Path) -> None:
        self._root: Path = workspace_root.resolve()

    def resolve(self, relative_path: str) -> Path:
        """Resolve a relative path inside the workspace.

        Args:
            relative_path: A path string (must be relative).

        Returns:
            The resolved absolute Path.

        Raises:
            PathResolverError: If the path escapes the workspace.
        """
        # Reject empty paths
        if not relative_path:
            raise PathResolverError("Path cannot be empty")

        # Reject absolute paths
        p = Path(relative_path)
        if p.is_absolute():
            raise PathResolverError("Absolute paths are not allowed")

        # Resolve and check for traversal
        resolved = (self._root / p).resolve()

        # Check that resolved path is within workspace
        try:
            resolved.relative_to(self._root)
        except ValueError:
            raise PathResolverError(f"Path escapes workspace: {relative_path}")

        # Check for symlink escape
        if resolved.is_symlink():
            real = resolved.resolve()
            try:
                real.relative_to(self._root)
            except ValueError:
                raise PathResolverError(f"Symlink escapes workspace: {relative_path}")

        return resolved

    def validate(self, path: Path) -> bool:
        """Check if an absolute path is within the workspace."""
        try:
            path.resolve().relative_to(self._root)
            return True
        except ValueError:
            return False
