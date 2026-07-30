"""Shell platform abstraction package.

See ``ShellProfiles`` for discovery and per-family execution profiles.
"""

from agent.shell.ShellProfiles import (
    CmdShellProfile,
    DiscoveredShell,
    PowerShellProfile,
    PosixShellProfile,
    ShellFamily,
    ShellNotFoundError,
    ShellProfile,
    defaultShell,
    discoverShells,
    isShellAvailable,
    resolveShell,
)

__all__ = [
    "CmdShellProfile",
    "DiscoveredShell",
    "PowerShellProfile",
    "PosixShellProfile",
    "ShellFamily",
    "ShellNotFoundError",
    "ShellProfile",
    "defaultShell",
    "discoverShells",
    "isShellAvailable",
    "resolveShell",
]
