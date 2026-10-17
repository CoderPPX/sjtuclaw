"""Stateless foreground commands with bounded capture and process-group cleanup."""
from __future__ import annotations

import asyncio
import codecs
import os
import signal
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Mapping, Any
from types import MappingProxyType

from agent.shell.ShellProfiles import ShellProfile, resolveShell
from agent.runtime.ToolResultPolicy import DEFAULT_TOOL_RESULT_MAX_CHARS, limitResult


@dataclass(frozen=True)
class CommandExecutionOptions:
    shell: ShellProfile
    default_timeout: int = 60
    base_env: Mapping[str, str] = field(default_factory=lambda: dict(os.environ), repr=False)


@dataclass(frozen=True)
class CommandResult:
    status: str
    exit_code: int | None
    signal: int | None
    workdir: str
    shell: str
    timeout_seconds: int
    duration_ms: int
    stdout: str
    stderr: str


class CommandExecutor:
    def __init__(self) -> None:
        self._base_env = dict(os.environ)

    def options(self, shell: str | None = None, timeout: int = 60) -> CommandExecutionOptions:
        return CommandExecutionOptions(resolveShell(shell), timeout, MappingProxyType(dict(self._base_env)))

    async def executeShell(self, command: str, cwd: Path, options: CommandExecutionOptions, timeout: int | None = None) -> dict[str, Any]:
        return await self._execute(options.shell.invocation(command), cwd, timeout or options.default_timeout, options.base_env, options.shell.executable)

    async def executeArgv(self, argv: list[str], cwd: Path, timeout: int = 60, base_env: Mapping[str, str] | None = None) -> dict[str, Any]:
        return await self._execute(argv, cwd, timeout, base_env or self._base_env, argv[0])

    async def _execute(self, argv: list[str], cwd: Path, timeout: int, env: Mapping[str, str], shell: str) -> dict[str, Any]:
        started = time.monotonic()
        process = await asyncio.create_subprocess_exec(*argv, cwd=cwd, env=dict(env), stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            **({"start_new_session": True} if os.name != "nt" else {"creationflags": 0x00000200}))
        job = None
        if os.name == "nt":
            from agent.shell.WindowsJob import WindowsJob
            try:
                job = WindowsJob(process.pid)
            except OSError:
                if process.returncode is None:
                    process.kill()
                await process.wait()
                raise
        streams: dict[str, str] = {"stdout": "", "stderr": ""}
        remaining = DEFAULT_TOOL_RESULT_MAX_CHARS
        truncated = False

        async def read(name: str, stream: asyncio.StreamReader) -> None:
            nonlocal remaining, truncated
            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            while True:
                chunk = await stream.read(8192)
                text = decoder.decode(chunk, final=not chunk)
                keep = text[:remaining]
                streams[name] += keep
                remaining -= len(keep)
                truncated |= len(keep) != len(text)
                if not chunk:
                    break

        readers = [asyncio.create_task(read(name, getattr(process, name))) for name in streams]

        async def cleanup() -> None:
            if os.name != "nt":
                for sig in (signal.SIGTERM, signal.SIGKILL):
                    try:
                        os.killpg(process.pid, sig)
                    except ProcessLookupError:
                        break
                    if sig == signal.SIGTERM:
                        await asyncio.sleep(1)
            elif job:
                job.close()
            try:
                await asyncio.wait_for(process.wait(), 2)
            except asyncio.TimeoutError:
                if process.returncode is None:
                    process.kill()
            for reader in readers:
                if not reader.done():
                    reader.cancel()
            await asyncio.gather(*readers, return_exceptions=True)

        timed_out = False
        try:
            async with asyncio.timeout(timeout):
                await process.wait()
                # Foreground command has ended; terminate surviving ordinary children.
                if os.name != "nt":
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                try:
                    await asyncio.wait_for(asyncio.gather(*readers), 1)
                except asyncio.TimeoutError:
                    truncated = True
        except TimeoutError:
            timed_out = True
        finally:
            task = asyncio.create_task(cleanup())
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                await task
                raise
        code = process.returncode
        result = CommandResult(status="timed_out" if timed_out else "completed", exit_code=None if timed_out else code,
            signal=-code if code is not None and code < 0 else None, workdir=str(cwd), shell=shell,
            timeout_seconds=timeout, duration_ms=int((time.monotonic()-started)*1000), **streams)
        return limitResult(asdict(result), truncated=truncated)
