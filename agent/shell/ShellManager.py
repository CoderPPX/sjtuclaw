"""Reusable, cancellation-aware shell state for Session workspaces."""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import subprocess
from pathlib import Path

from agent.shell import (
    DiscoveredShell,
    ShellFamily,
    ShellProfile,
    discoverShells,
    resolveShell,
)


_SHELLS_ROOT = Path("data/shells")


class ShellState:
    def __init__(self, cwd: Path, env_file: Path, cwd_file: Path) -> None:
        self.cwd = cwd
        self.env_file = env_file
        self.cwd_file = cwd_file


class ShellManager:
    """Persist one reusable shell state per Session."""

    def __init__(self, shell_name: str | None = None) -> None:
        self._profile: ShellProfile = resolveShell(shell_name)
        self._shells: dict[str, ShellState] = {}

    def configuredShell(self) -> str:
        return self._profile.name

    def shellFamily(self) -> ShellFamily:
        return self._profile.family

    def availableShells(self) -> list[DiscoveredShell]:
        return discoverShells()

    def setShell(self, shell_name: str | None) -> str:
        self._profile = resolveShell(shell_name)
        self._shells.clear()
        if _SHELLS_ROOT.exists():
            shutil.rmtree(_SHELLS_ROOT, ignore_errors=True)
        return self._profile.name

    def has(self, session_id: str) -> bool:
        return session_id in self._shells

    def deleteForSession(self, session_id: str) -> None:
        self._shells.pop(session_id, None)
        shell_dir = _SHELLS_ROOT / session_id
        if shell_dir.exists():
            shutil.rmtree(shell_dir, ignore_errors=True)

    def _envFile(self, shell_dir: Path) -> Path:
        return shell_dir / f"env{self._profile.envFileSuffix}"

    def get(self, session_id: str) -> ShellState | None:
        state = self._shells.get(session_id)
        if state is not None:
            return state
        shell_dir = (_SHELLS_ROOT / session_id).resolve()
        cwd_file = shell_dir / "cwd"
        env_file = self._envFile(shell_dir)
        if not cwd_file.exists():
            return None
        try:
            cwd = Path(cwd_file.read_text(encoding="utf-8").strip())
        except OSError:
            return None
        state = ShellState(cwd, env_file, cwd_file)
        self._shells[session_id] = state
        return state

    def start(self, session_id: str, cwd: Path) -> ShellState:
        self.close(session_id)
        shell_dir = (_SHELLS_ROOT / session_id).resolve()
        shell_dir.mkdir(parents=True, exist_ok=True)
        env_file = self._envFile(shell_dir)
        cwd_file = shell_dir / "cwd"
        env_file.write_text(self._profile.emptyEnvContent(), encoding="utf-8")
        cwd_file.write_text(str(cwd), encoding="utf-8")
        state = ShellState(cwd, env_file, cwd_file)
        self._shells[session_id] = state
        return state

    def updateCwd(self, session_id: str, cwd: Path) -> None:
        state = self._shells.get(session_id)
        if state is not None:
            state.cwd = cwd
            try:
                state.cwd_file.write_text(str(cwd), encoding="utf-8")
            except OSError:
                pass

    def close(self, session_id: str) -> None:
        state = self._shells.pop(session_id, None)
        if state is not None:
            shutil.rmtree(state.env_file.parent, ignore_errors=True)

    def runCommand(self, state: ShellState, command: str, timeout: int) -> tuple[str, str, int, Path, bool]:
        shell_dir = state.env_file.parent
        wrapper_path = shell_dir / f"wrapper{self._profile.wrapperSuffix}"
        wrapper_path.write_text(
            self._profile.buildWrapper(command, state.env_file, state.cwd_file),
            encoding="utf-8",
        )
        timed_out = False
        try:
            proc = subprocess.run(
                self._profile.invocation(wrapper_path),
                cwd=str(state.cwd), capture_output=True, text=True, timeout=timeout,
            )
            stdout, stderr, exit_code = proc.stdout or "", proc.stderr or "", proc.returncode
        except subprocess.TimeoutExpired as error:
            timed_out = True
            out, err = error.stdout or "", error.stderr or ""
            stdout = out.decode("utf-8", "replace") if isinstance(out, bytes) else out
            stderr = err.decode("utf-8", "replace") if isinstance(err, bytes) else err
            exit_code = -1
        try:
            new_cwd = Path(self._profile.parseCwd(state.cwd_file.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            new_cwd = state.cwd
        self._profile.finalizeEnv(state.env_file)
        return stdout, stderr, exit_code, new_cwd, timed_out

    async def runCommandAsync(self, state: ShellState, command: str, timeout: int) -> tuple[str, str, int, Path, bool]:
        shell_dir = state.env_file.parent
        wrapper_path = shell_dir / f"wrapper{self._profile.wrapperSuffix}"
        await asyncio.to_thread(
            wrapper_path.write_text,
            self._profile.buildWrapper(command, state.env_file, state.cwd_file),
            encoding="utf-8",
        )
        kwargs = {
            "cwd": str(state.cwd),
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
        }
        if os.name != "nt":
            kwargs["start_new_session"] = True
        process = await asyncio.create_subprocess_exec(
            *self._profile.invocation(wrapper_path), **kwargs
        )
        timed_out = False

        async def stop_process() -> None:
            if process.returncode is not None:
                return
            try:
                if os.name != "nt":
                    os.killpg(process.pid, signal.SIGTERM)
                else:
                    process.terminate()
            except (ProcessLookupError, PermissionError):
                pass
            try:
                await asyncio.wait_for(process.wait(), timeout=1.0)
            except asyncio.TimeoutError:
                try:
                    if os.name != "nt":
                        os.killpg(process.pid, signal.SIGKILL)
                    else:
                        process.kill()
                except (ProcessLookupError, PermissionError):
                    pass
                await process.wait()

        try:
            raw_out, raw_err = await asyncio.wait_for(process.communicate(), timeout=timeout)
            stdout = raw_out.decode("utf-8", "replace") if isinstance(raw_out, bytes) else raw_out or ""
            stderr = raw_err.decode("utf-8", "replace") if isinstance(raw_err, bytes) else raw_err or ""
            exit_code = process.returncode
        except asyncio.TimeoutError:
            timed_out = True
            await stop_process()
            stdout, stderr, exit_code = "", "", -1
        except asyncio.CancelledError:
            await stop_process()
            raise
        try:
            new_cwd = Path(await asyncio.to_thread(
                state.cwd_file.read_text, encoding="utf-8", errors="replace"
            ))
            new_cwd = Path(self._profile.parseCwd(str(new_cwd)))
        except OSError:
            new_cwd = state.cwd
        await asyncio.to_thread(self._profile.finalizeEnv, state.env_file)
        return stdout, stderr, exit_code, new_cwd, timed_out
