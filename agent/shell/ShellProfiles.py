"""Discover host shells and construct native command argv; no persistent state."""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

ShellFamily = Literal["posix", "fish", "cmd", "powershell"]

# Candidate shells per platform, in preference order. ``discoverShells`` also
# reads /etc/shells on unix so distro-specific shells are picked up.
_POSIX_CANDIDATES: tuple[str, ...] = ("bash", "zsh", "sh", "dash", "fish")
_NT_PREFERRED: tuple[str, ...] = ("powershell", "pwsh", "cmd")


class ShellNotFoundError(Exception):
    """Raised when a configured shell name cannot be resolved on this platform."""
    pass


@dataclass
class DiscoveredShell:
    """A shell found on the current platform, ready to be turned into a profile."""

    name: str
    path: str
    family: ShellFamily
    version: str = ""


class ShellProfile:
    """Resolved executable and native noninteractive invocation."""
    family = "posix"

    def __init__(self, executable: str) -> None:
        self.executable = executable

    @property
    def name(self) -> str:
        return Path(self.executable).name

    def invocation(self, command: str) -> list[str]:
        return [self.executable, "-c", command]


class PosixShellProfile(ShellProfile):
    pass


class FishShellProfile(ShellProfile):
    family = "fish"


class CmdShellProfile(ShellProfile):
    family = "cmd"

    def invocation(self, command: str) -> list[str]:
        return [self.executable, "/d", "/s", "/c", command]


class PowerShellProfile(ShellProfile):
    family = "powershell"

    def invocation(self, command: str) -> list[str]:
        return [self.executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command]


# ── Discovery + resolution ────────────────────────────────────────────────────


def discoverShells() -> list[DiscoveredShell]:
    """Probe the current platform for installed shells.

    unix: candidates from ``shutil.which`` plus any extra login shells listed
    in ``/etc/shells``. windows: cmd.exe (always present under SystemRoot),
    then powershell/pwsh via ``shutil.which``.
    """
    if os.name == "nt":
        return _discoverNt()
    return _discoverPosix()


def _discoverPosix() -> list[DiscoveredShell]:
    candidates: list[str] = list(_POSIX_CANDIDATES)
    # /etc/shells lists valid login shells on most unix systems (macOS, Linux
    # distros); merge in any names we don't already cover.
    etc = Path("/etc/shells")
    if etc.exists():
        try:
            for line in etc.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                name = Path(line).name
                if name and name not in candidates:
                    candidates.append(name)
        except OSError:
            pass

    found: list[DiscoveredShell] = []
    seen: set[str] = set()
    for name in candidates:
        path = shutil.which(name)
        if path and name not in seen:
            seen.add(name)
            found.append(DiscoveredShell(name=name, path=path, family="fish" if name == "fish" else "posix"))
    return found


def _discoverNt() -> list[DiscoveredShell]:
    found: list[DiscoveredShell] = []
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    cmd_path = Path(sysroot) / "System32" / "cmd.exe"
    if cmd_path.exists():
        found.append(DiscoveredShell(name="cmd", path=str(cmd_path), family="cmd"))
    for name in ("powershell", "pwsh"):
        path = shutil.which(name) or shutil.which(name + ".exe")
        if path:
            found.append(DiscoveredShell(name=name, path=path, family="powershell"))
    return found


def defaultShell() -> DiscoveredShell:
    """Return the platform-preferred shell among those discovered."""
    shells = discoverShells()
    if not shells:
        raise ShellNotFoundError("no shells discovered on this platform")
    preferred = ("bash", "zsh", "sh", "dash") if os.name != "nt" else _NT_PREFERRED
    for pref in preferred:
        for s in shells:
            if s.name == pref:
                return s
    return shells[0]


def isShellAvailable(name: str) -> bool:
    """True if *name* matches a shell discoverable on this platform."""
    return any(s.name == name for s in discoverShells())


def resolveShell(name: str | None) -> ShellProfile:
    """Resolve a configured shell name (or None for auto) to a ShellProfile.

    Raises ``ShellNotFoundError`` if *name* is set but not installed, so the
    caller can surface a clear configuration error.
    """
    shells = discoverShells()
    if not name:
        chosen = defaultShell()
    else:
        chosen = next((s for s in shells if s.name == name), None)
        if chosen is None:
            raise ShellNotFoundError(
                f"shell '{name}' is not available on this platform; "
                f"discovered: {[s.name for s in shells] or 'none'}"
            )
    return _profileFor(chosen)


def _profileFor(shell: DiscoveredShell) -> ShellProfile:
    if shell.family == "fish":
        return FishShellProfile(shell.path)
    if shell.family == "posix":
        return PosixShellProfile(shell.path)
    if shell.family == "cmd":
        return CmdShellProfile(shell.path)
    return PowerShellProfile(shell.path)
