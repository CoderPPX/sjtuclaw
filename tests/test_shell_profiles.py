"""Tests for the shell platform abstraction (agent/shell/ShellProfiles.py).

Covers:
  - discovery on the current platform (posix) and a simulated windows host
  - per-family wrapper script content (posix / cmd / powershell)
  - cmd env-capture -> re-sourceable transform (finalizeEnv)
  - resolution + ShellNotFoundError on unknown names
  - ShellManager: configured/available shells, runtime setShell, env/cwd round-trip

Runs with: python -m unittest tests.test_shell_profiles -v
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.shell import (  # noqa: E402
    CmdShellProfile,
    DiscoveredShell,
    PowerShellProfile,
    PosixShellProfile,
    ShellNotFoundError,
    defaultShell,
    discoverShells,
    isShellAvailable,
    resolveShell,
)
from agent.shell.ShellProfiles import _profileFor  # noqa: E402


class DiscoveryTests(unittest.TestCase):
    def test_discover_current_platform_nonempty(self) -> None:
        shells = discoverShells()
        self.assertTrue(shells, "expected at least one shell on this platform")
        for s in shells:
            self.assertTrue(s.name)
            self.assertTrue(s.path)
            self.assertIn(s.family, ("posix", "fish", "cmd", "powershell"))

    def test_is_shell_available(self) -> None:
        shells = discoverShells()
        for s in shells:
            self.assertTrue(isShellAvailable(s.name))
        self.assertFalse(isShellAvailable("definitely-not-a-shell-xyz"))

    def test_default_shell_is_discovered(self) -> None:
        d = defaultShell()
        self.assertIn(d.name, [s.name for s in discoverShells()])

    def test_resolve_none_returns_default_profile(self) -> None:
        p = resolveShell(None)
        self.assertEqual(p.name, defaultShell().name)

    def test_resolve_known_shell(self) -> None:
        shells = discoverShells()
        first = shells[0]
        p = resolveShell(first.name)
        self.assertEqual(p.executable, first.path)
        self.assertEqual(p.family, first.family)

    def test_resolve_unknown_raises(self) -> None:
        with self.assertRaises(ShellNotFoundError):
            resolveShell("no-such-shell-xyz")

    @unittest.skipUnless(os.name != "nt" and isShellAvailable("bash"),
                         "requires a posix host with bash")
    def test_resolve_bash_is_posix_profile(self) -> None:
        p = resolveShell("bash")
        self.assertIsInstance(p, PosixShellProfile)
        self.assertEqual(p.family, "posix")

    def test_discover_windows_simulated(self) -> None:
        """Simulate a Windows host for _discoverNt (no os.name patch: pathlib
        dispatches Path() on os.name at call time in 3.12, so patching it would
        try to instantiate WindowsPath on a posix host)."""
        from agent.shell.ShellProfiles import _discoverNt
        tmp = Path(tempfile.mkdtemp(prefix="sjtuclaw_shell_"))
        try:
            sysroot = tmp / "sysroot"
            sys32 = sysroot / "System32"
            sys32.mkdir(parents=True)
            (sys32 / "cmd.exe").write_text("")
            fake_ps = tmp / "powershell.exe"
            fake_ps.write_text("")
            real_which = shutil.which

            def fake_which(name: str) -> str | None:
                if name in ("powershell", "powershell.exe"):
                    return str(fake_ps)
                if name in ("pwsh", "pwsh.exe"):
                    return None
                return real_which(name)

            with mock.patch.dict(os.environ, {"SystemRoot": str(sysroot)}), \
                 mock.patch("agent.shell.ShellProfiles.shutil.which",
                            side_effect=fake_which):
                shells = _discoverNt()
            names = [s.name for s in shells]
            self.assertIn("cmd", names)
            self.assertIn("powershell", names)
            for s in shells:
                self.assertIn(s.family, ("cmd", "powershell"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class ProfileContentTests(unittest.TestCase):
    def test_posix_wrapper(self) -> None:
        p = PosixShellProfile("/usr/bin/bash")
        self.assertEqual(p.invocation('echo "hi"'), [p.executable, "-c", 'echo "hi"'])

    def test_cmd_wrapper(self) -> None:
        p = CmdShellProfile("cmd.exe")
        self.assertEqual(p.invocation("dir"), ["cmd.exe", "/d", "/s", "/c", "dir"])

    def test_cmd_has_no_environment_roundtrip(self) -> None:
        self.assertFalse(hasattr(CmdShellProfile("cmd.exe"), "finalizeEnv"))

    def test_powershell_wrapper(self) -> None:
        p = PowerShellProfile("pwsh")
        self.assertEqual(p.invocation("Get-Date"), ["pwsh", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", "Get-Date"])

    def test_profile_for_each_family(self) -> None:
        self.assertIsInstance(
            _profileFor(DiscoveredShell("bash", "/bin/bash", "posix")),
            PosixShellProfile)
        self.assertIsInstance(
            _profileFor(DiscoveredShell("cmd", r"C:\cmd.exe", "cmd")),
            CmdShellProfile)
        self.assertIsInstance(
            _profileFor(DiscoveredShell("pwsh", "/usr/bin/pwsh", "powershell")),
            PowerShellProfile)


class CommandOptionsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._cwd = os.getcwd()
        self._tmp = tempfile.mkdtemp(prefix="sjtuclaw_sm_")
        os.chdir(self._tmp)

    def tearDown(self) -> None:
        os.chdir(self._cwd)
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_configured_and_available(self) -> None:
        from agent.shell.CommandExecutor import CommandExecutor
        self.assertIn(CommandExecutor().options().shell.name, [s.name for s in discoverShells()])

    def test_set_shell_unknown_raises(self) -> None:
        from agent.shell.CommandExecutor import CommandExecutor
        with self.assertRaises(ShellNotFoundError):
            CommandExecutor().options("no-such-shell-xyz")

    def test_options_are_run_snapshots(self) -> None:
        from agent.shell.CommandExecutor import CommandExecutor
        executor = CommandExecutor()
        first = executor.options(timeout=60)
        second = executor.options(timeout=100)
        self.assertEqual(first.default_timeout, 60)
        self.assertEqual(second.default_timeout, 100)
        self.assertIsNot(first.base_env, second.base_env)

    @unittest.skipUnless(os.name != "nt" and isShellAvailable("sh"),
                         "requires a posix host with sh")
    def test_run_command_with_explicit_sh(self) -> None:
        import asyncio
        from agent.shell.CommandExecutor import CommandExecutor
        executor = CommandExecutor()
        result = asyncio.run(executor.executeShell("echo shell-ok", Path(self._tmp), executor.options("sh"), 10))
        self.assertEqual(result["content"]["exit_code"], 0)
        self.assertIn("shell-ok", result["content"]["stdout"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
