"""Shared JSON persistence helpers.

The per-object stores (SessionStore, SchedulerStore, ApprovalStore, MemoryStore,
AttachmentIndex) all serialize objects to JSON files. These helpers give them
one atomic write + read path so a crash mid-write cannot leave a truncated or
corrupt file (temp file + os.replace) - the same guarantee AttachmentIndex has.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


_thread_locks: dict[str, threading.RLock] = {}
_thread_locks_guard = threading.Lock()


def _threadLock(path: Path) -> threading.RLock:
    key = str(path.resolve())
    with _thread_locks_guard:
        lock = _thread_locks.get(key)
        if lock is None:
            lock = threading.RLock()
            _thread_locks[key] = lock
        return lock


@contextmanager
def jsonFileLock(path: Path, *, exclusive: bool = True) -> Iterator[None]:
    """Lock a JSON path across threads and processes.

    A stable ``<name>.lock`` sidecar is used because ``os.replace`` changes the
    inode behind the JSON path. POSIX supports shared read locks; Windows uses
    an exclusive one-byte lock for both reads and writes.
    """
    lock_path = path.with_name(path.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    thread_lock = _threadLock(lock_path)
    with thread_lock:
        with lock_path.open("a+b") as lock_file:
            if os.name == "nt":
                import msvcrt

                lock_file.seek(0, os.SEEK_END)
                if lock_file.tell() == 0:
                    lock_file.write(b"\0")
                    lock_file.flush()
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
                fcntl.flock(lock_file.fileno(), mode)
                try:
                    yield
                finally:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def atomicWriteJson(path: Path, data: Any, indent: int = 2, ensure_ascii: bool = False) -> None:
    """Atomically write JSON to ``path`` (temp file + os.replace).

    A crash mid-write cannot leave a truncated/corrupt file: the temp file is
    written fully, then atomically renamed onto the target. Raises OSError on
    failure (callners wrap it in their store-specific error).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=indent, ensure_ascii=ensure_ascii)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def restrictPrivate(path: Path, mode: int = 0o600) -> None:
    """Best-effort owner-only permissions for a file that holds credentials."""
    try:
        if path.exists():
            os.chmod(path, mode)
    except OSError:
        pass


def readJsonFile(path: Path) -> Any:
    """Read and parse JSON from ``path`` (UTF-8). Raises json.JSONDecodeError."""
    return json.loads(path.read_text(encoding="utf-8"))


def atomicWriteText(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Atomically write text to ``path`` (temp file + os.replace).

    The temp name is unique because a fixed one is not: two processes writing
    the same target - the desktop app and a webserver saving a prompt - would
    otherwise overwrite each other's half-written temp before either rename.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
