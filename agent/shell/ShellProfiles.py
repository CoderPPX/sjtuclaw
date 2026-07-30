"""Shell platform abstraction: discovery + per-family execution profiles.

Resolves the configured shell to a real executable and builds the wrapper
script ShellManager uses to run a command with persistent cwd + exported env.

Three shell families, each encapsulating its own restore/capture mechanics:
  - posix:      bash, zsh, sh, dash, fish  (``. env.sh`` restore, ``export -p`` capture)
  - cmd:        cmd.exe                    (``call env.bat`` restore, ``set`` capture + encode)
  - powershell: powershell.exe / pwsh      (JSON env round-trip via ConvertTo/From-Json)

This is a *leaf* module: it has no in-agent imports, so it is safe to depend on
from both ``agent.context`` (RuntimeConfig validation) and ``agent.tools``
(ShellManager execution) without creating an import cycle.
"""

from __future__ import annotations

import os
import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

ShellFamily = Literal["posix", "cmd", "powershell"]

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


class ShellProfile(ABC):
    """Builds the wrapper script + subprocess argv for one shell family.

    The wrapper is written to a file (``wrapper<suffix>``) and executed via
    ``invocation(wrapper_path)`` so each family controls its own quoting and
    script-file semantics. Env state is persisted to ``env<envFileSuffix>``;
    families that emit a non-directly-sourceable capture override
    ``finalizeEnv`` to transform it into re-sourceable form.
    """

    family: ShellFamily
    envFileSuffix: str
    wrapperSuffix: str

    def __init__(self, executable: str) -> None:
        self.executable: str = executable

    @property
    def name(self) -> str:
        return Path(self.executable).name

    @abstractmethod
    def buildWrapper(self, command: str, env_file: Path, cwd_file: Path) -> str:
        """Return the wrapper script text that restores env, runs *command*,
        then captures cwd + env into the given files."""
        ...

    @abstractmethod
    def invocation(self, wrapper_path: Path) -> list[str]:
        """Return the subprocess argv that executes the wrapper script file."""
        ...

    @abstractmethod
    def parseCwd(self, text: str) -> str:
        """Parse the cwd file content into a clean directory path."""
        ...

    @abstractmethod
    def emptyEnvContent(self) -> str:
        """Initial content for a fresh env file (restores nothing)."""
        ...

    def finalizeEnv(self, env_file: Path) -> None:
        """Post-process the captured env file into re-sourceable form.

        Default: no-op (the wrapper already wrote the env file in final form).
        cmd overrides this to turn raw ``set`` output into ``set "K=V"`` lines.
        """
        return None


# ── POSIX family (bash / zsh / sh / dash / fish) ──────────────────────────────


class PosixShellProfile(ShellProfile):
    """POSIX-compatible shells.

    Restore via ``.`` (POSIX dot-source, works in bash/zsh/sh/dash); capture
    via ``export -p`` (POSIX-portable: bash emits ``declare -x``, dash emits
    ``export VAR=...`` - both re-sourceable by the *same* shell that produced
    them, which is guaranteed since the executable is fixed per runtime).
    """

    family = "posix"
    envFileSuffix = ".sh"
    wrapperSuffix = ".sh"

    def buildWrapper(self, command: str, env_file: Path, cwd_file: Path) -> str:
        env = str(env_file)
        cwd = str(cwd_file)
        return (
            f'. "{env}" 2>/dev/null\n'
            f"{command}\n"
            f"__ec=$?\n"
            f'pwd > "{cwd}"\n'
            f'export -p > "{env}"\n'
            f"exit $__ec\n"
        )

    def invocation(self, wrapper_path: Path) -> list[str]:
        return [self.executable, str(wrapper_path)]

    def parseCwd(self, text: str) -> str:
        return text.strip()

    def emptyEnvContent(self) -> str:
        return ""


# ── cmd.exe family ────────────────────────────────────────────────────────────


class CmdShellProfile(ShellProfile):
    """Windows cmd.exe.

    Restore via ``call env.bat``; capture raw env via ``set > env.raw`` then
    ``finalizeEnv`` rewrites it as ``@set "K=V"`` lines for the next run.
    cwd is captured via ``cd > cwd``. The wrapper is a batch file invoked with
    ``cmd.exe /c``.
    """

    family = "cmd"
    envFileSuffix = ".bat"
    wrapperSuffix = ".bat"

    def buildWrapper(self, command: str, env_file: Path, cwd_file: Path) -> str:
        env = str(env_file)
        raw = str(env_file.with_suffix(".raw"))
        cwd = str(cwd_file)
        return (
            "@echo off\n"
            "chcp 65001 >nul 2>&1\n"
            f'call "{env}" 2>nul\n'
            f"{command}\n"
            "set __ec=%errorlevel%\n"
            f'cd > "{cwd}"\n'
            f'set > "{raw}"\n'
            "exit /b %__ec%\n"
        )

    def invocation(self, wrapper_path: Path) -> list[str]:
        return [self.executable, "/c", str(wrapper_path)]

    def parseCwd(self, text: str) -> str:
        return text.strip()

    def emptyEnvContent(self) -> str:
        return ""

    def finalizeEnv(self, env_file: Path) -> None:
        raw = env_file.with_suffix(".raw")
        if not raw.exists():
            return
        try:
            text = raw.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        lines: list[str] = []
        for line in text.splitlines():
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key:
                lines.append(f'@set "{key}={value}"')
        env_file.write_text(
            ("\r\n".join(lines) + "\r\n") if lines else "",
            encoding="utf-8",
        )


# ── PowerShell family (powershell.exe / pwsh) ────────────────────────────────


class PowerShellProfile(ShellProfile):
    """Windows PowerShell (5.1 ``powershell.exe`` or 7+ ``pwsh``).

    Env is round-tripped through a JSON file: restore reads env.json back into
    the process env via ``Set-Item env:``; capture serializes ``Get-ChildItem
    env:`` to JSON. cwd via ``(Get-Location).Path``. The wrapper is a ``.ps1``
    invoked with ``-NoProfile -File``.
    """

    family = "powershell"
    envFileSuffix = ".json"
    wrapperSuffix = ".ps1"

    def buildWrapper(self, command: str, env_file: Path, cwd_file: Path) -> str:
        env = str(env_file)
        cwd = str(cwd_file)
        return (
            f"if (Test-Path '{env}') {{ try {{\n"
            f"  (Get-Content '{env}' -Raw -Encoding UTF8 | ConvertFrom-Json)"
            f".PSObject.Properties | ForEach-Object {{\n"
            f"    Set-Item -Path \"env:$($_.Name)\" -Value $_.Value\n"
            f"  }}\n"
            f"}} catch {{ }} }}\n"
            f"{command}\n"
            f"$__ec = $LASTEXITCODE\n"
            f"if ($null -eq $__ec) {{ $__ec = if ($?) {{ 0 }} else {{ 1 }} }}\n"
            f"(Get-Location).Path | Set-Content -Path '{cwd}' -Encoding UTF8\n"
            f"Get-ChildItem env: | ForEach-Object {{\n"
            f"  [PSCustomObject]@{{ Name = $_.Name; Value = $_.Value }}\n"
            f"}} | ConvertTo-Json -Depth 2 | Set-Content -Path '{env}' -Encoding UTF8\n"
            f"exit $__ec\n"
        )

    def invocation(self, wrapper_path: Path) -> list[str]:
        return [self.executable, "-NoProfile", "-File", str(wrapper_path)]

    def parseCwd(self, text: str) -> str:
        return text.strip()

    def emptyEnvContent(self) -> str:
        return "{}"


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
            found.append(DiscoveredShell(name=name, path=path, family="posix"))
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
    if shell.family == "posix":
        return PosixShellProfile(shell.path)
    if shell.family == "cmd":
        return CmdShellProfile(shell.path)
    return PowerShellProfile(shell.path)
