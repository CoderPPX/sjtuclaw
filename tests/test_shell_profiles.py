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
from agent.tools.WorkspaceTools import ShellManager  # noqa: E402


class DiscoveryTests(unittest.TestCase):
    def test_discover_current_platform_nonempty(self) -> None:
        shells = discoverShells()
        self.assertTrue(shells, "expected at least one shell on this platform")
        for s in shells:
            self.assertTrue(s.name)
            self.assertTrue(s.path)
            self.assertIn(s.family, ("posix", "cmd", "powershell"))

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
        self.assertEqual(p.envFileSuffix, ".sh")
        self.assertEqual(p.wrapperSuffix, ".sh")
        w = p.buildWrapper("echo hi", Path("/d/env.sh"), Path("/d/cwd"))
        # POSIX dot-source restore, portable export capture, cwd capture, exit.
        self.assertIn('. "/d/env.sh"', w)
        self.assertIn("echo hi", w)
        self.assertIn("export -p > \"/d/env.sh\"", w)
        self.assertIn("pwd > \"/d/cwd\"", w)
        self.assertIn("exit $__ec", w)
        self.assertEqual(p.invocation(Path("/d/wrapper.sh")),
                         ["/usr/bin/bash", "/d/wrapper.sh"])
        self.assertEqual(p.parseCwd("  /tmp/x\n"), "/tmp/x")
        self.assertEqual(p.emptyEnvContent(), "")

    def test_cmd_wrapper(self) -> None:
        p = CmdShellProfile(r"C:\Windows\System32\cmd.exe")
        self.assertEqual(p.envFileSuffix, ".bat")
        self.assertEqual(p.wrapperSuffix, ".bat")
        w = p.buildWrapper("dir", Path("/d/env.bat"), Path("/d/cwd"))
        self.assertIn("@echo off", w)
        self.assertIn('call "/d/env.bat"', w)
        self.assertIn("dir", w)
        self.assertIn("set __ec=%errorlevel%", w)
        self.assertIn('cd > "/d/cwd"', w)
        self.assertIn('set > "/d/env.raw"', w)
        self.assertIn("exit /b %__ec%", w)
        self.assertEqual(p.invocation(Path("/d/wrapper.bat")),
                         [r"C:\Windows\System32\cmd.exe", "/c", "/d/wrapper.bat"])

    def test_cmd_finalize_env_transforms_set_output(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="sjtuclaw_cmdenv_"))
        try:
            env_bat = tmp / "env.bat"
            raw = tmp / "env.raw"
            # Raw `set` output: K=V lines (plus a non-pair line to skip).
            raw.write_text("PATH=/usr/bin\nFOO=bar\nNOT_A_PAIR\nEMPTY=\n",
                           encoding="utf-8")
            CmdShellProfile("cmd.exe").finalizeEnv(env_bat)
            text = env_bat.read_text(encoding="utf-8")
            self.assertIn('@set "PATH=/usr/bin"', text)
            self.assertIn('@set "FOO=bar"', text)
            self.assertIn('@set "EMPTY="', text)
            self.assertNotIn("NOT_A_PAIR", text)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_powershell_wrapper(self) -> None:
        p = PowerShellProfile("/usr/bin/pwsh")
        self.assertEqual(p.envFileSuffix, ".json")
        self.assertEqual(p.wrapperSuffix, ".ps1")
        w = p.buildWrapper("Get-Date", Path("/d/env.json"), Path("/d/cwd"))
        self.assertIn("ConvertFrom-Json", w)
        self.assertIn("Get-ChildItem env:", w)
        self.assertIn("ConvertTo-Json", w)
        self.assertIn("(Get-Location).Path", w)
        self.assertIn("exit $__ec", w)
        self.assertEqual(p.invocation(Path("/d/wrapper.ps1")),
                         ["/usr/bin/pwsh", "-NoProfile", "-File", "/d/wrapper.ps1"])
        self.assertEqual(p.emptyEnvContent(), "{}")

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


class ShellManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._cwd = os.getcwd()
        self._tmp = tempfile.mkdtemp(prefix="sjtuclaw_sm_")
        os.chdir(self._tmp)

    def tearDown(self) -> None:
        os.chdir(self._cwd)
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_configured_and_available(self) -> None:
        sm = ShellManager()
        self.assertIn(sm.configuredShell(), [s.name for s in sm.availableShells()])

    def test_set_shell_unknown_raises(self) -> None:
        sm = ShellManager()
        with self.assertRaises(ShellNotFoundError):
            sm.setShell("no-such-shell-xyz")

    def test_set_shell_clears_sessions(self) -> None:
        sm = ShellManager()
        # Plant a fake per-session shell dir + in-memory state.
        sm.start("sess", Path(self._tmp))
        self.assertTrue(sm.has("sess"))
        # Switching to a valid (auto) shell discards existing shell state.
        sm.setShell(None)
        self.assertFalse(sm.has("sess"))

    @unittest.skipUnless(os.name != "nt" and isShellAvailable("sh"),
                         "requires a posix host with sh")
    def test_run_command_with_explicit_sh(self) -> None:
        """End-to-end run_command through a non-bash posix profile (sh)."""
        ws = Path(self._tmp) / "ws"
        ws.mkdir()
        sm = ShellManager("sh")
        self.assertEqual(sm.shellFamily(), "posix")
        state = sm.start("sess", ws)
        out, err, code, new_cwd, timed = sm.runCommand(state, "echo shell-ok", 10)
        self.assertEqual(code, 0)
        self.assertIn("shell-ok", out)
        self.assertEqual(new_cwd, ws)


if __name__ == "__main__":
    unittest.main(verbosity=2)
