"""Bounded text reads and atomic, conflict-checked text mutations."""
from __future__ import annotations

from contextlib import contextmanager
import difflib
import hashlib
import os
from pathlib import Path
import stat
import tempfile
import threading
from typing import Any, Iterator
from weakref import WeakValueDictionary

from pydantic import BaseModel, ConfigDict, Field

from agent.runtime.ToolResultPolicy import DEFAULT_TOOL_RESULT_MAX_CHARS, limitResult, serialize


class FileOperationError(ValueError):
    """An invalid read/edit or an externally changed mutation target."""


class Replacement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    old_text: str = Field(min_length=1, description="Exact, unique text in the original file. Replacements must not overlap.")
    new_text: str = Field(description="Replacement text; an empty string deletes the matched text.")


_locks: WeakValueDictionary[str, Any] = WeakValueDictionary()
_registry_lock = threading.Lock()


@contextmanager
def _fileLock(path: Path) -> Iterator[None]:
    with _registry_lock:
        key = str(path)
        lock = _locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _locks[key] = lock
    with lock:
        yield


def snapshot(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def fingerprint(data: bytes | None) -> str | None:
    return hashlib.sha256(data).hexdigest() if data is not None else None


def _decode(data: bytes) -> str:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise FileOperationError("File is not valid UTF-8 text") from error
    if "\0" in text:
        raise FileOperationError("Binary files are not supported")
    return text


def readFile(path: Path, offset: int, limit: int | None) -> dict[str, Any]:
    """Return whole lines fitting the shared JSON result budget, with continuation."""
    if offset < 1 or limit is not None and limit < 1:
        raise FileOperationError("offset and limit must be positive integers; offset is a 1-based line number")
    # Strict streaming decoding rejects malformed selected text rather than replacing bytes.
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for _ in range(offset - 1):
            saw_data = False
            while True:
                skipped = handle.readline(DEFAULT_TOOL_RESULT_MAX_CHARS + 1)
                if not skipped:
                    if not saw_data:
                        raise FileOperationError(f"offset {offset} is beyond end of file")
                    break
                saw_data = True
                if "\0" in skipped:
                    raise FileOperationError("Binary files are not supported")
                if skipped.endswith(("\n", "\r")):
                    break
        text = ""
        count = 0
        truncated = False
        eof = False
        while limit is None or count < limit:
            # A bounded readline prevents a huge single line from allocating the whole file.
            line = handle.readline(DEFAULT_TOOL_RESULT_MAX_CHARS + 1)
            if "\0" in line:
                raise FileOperationError("Binary files are not supported")
            if not line:
                eof = True
                break
            candidate = {"path": str(path), "start_line": offset, "end_line": offset + count,
                         "eof": False, "next_offset": offset + count + 1, "text": text + line}
            if len(serialize(candidate)) > DEFAULT_TOOL_RESULT_MAX_CHARS:
                if count == 0:
                    raise FileOperationError(f"Line {offset} exceeds the output budget; inspect it with run_command")
                truncated = True
                break
            text += line
            count += 1
        if not truncated and not eof:
            eof = not bool(handle.read(1))
        if count == 0 and offset != 1:
            raise FileOperationError(f"offset {offset} is beyond end of file")
    value = {"path": str(path), "start_line": offset, "end_line": offset + count - 1,
             "eof": eof, "next_offset": None if eof else offset + count, "text": text}
    return limitResult(value, truncated=truncated)


def prepareEdit(data: bytes | None, edits: list[Replacement]) -> tuple[bytes, str]:
    if data is None:
        raise FileOperationError("File does not exist; use write_file to create it")
    if not edits:
        raise FileOperationError("edits must contain at least one replacement")
    original = _decode(data)
    # Normalize line endings only; never normalize spaces, tabs, case or punctuation.
    source = original.replace("\r\n", "\n")
    ranges: list[tuple[int, int, str]] = []
    for index, edit in enumerate(edits, 1):
        old = edit.old_text.replace("\r\n", "\n")
        new = edit.new_text.replace("\r\n", "\n")
        if "\0" in new:
            raise FileOperationError(f"edits[{index}].new_text contains NUL; binary edits are unsupported")
        start = source.find(old)
        if start < 0:
            raise FileOperationError(f"edits[{index}].old_text was not found; re-read the file")
        if source.find(old, start + 1) >= 0:
            raise FileOperationError(f"edits[{index}].old_text matches multiple regions; include unique context")
        ranges.append((start, start + len(old), new))
    ranges.sort(key=lambda item: item[0])
    if any(left[1] > right[0] for left, right in zip(ranges, ranges[1:])):
        raise FileOperationError("edits contain overlapping regions; merge nearby changes")
    updated = source
    for start, end, new in reversed(ranges):
        updated = updated[:start] + new + updated[end:]
    if updated == source:
        raise FileOperationError("edit produced no change")
    # Preserve untouched bytes, including mixed line endings; new lines follow the first original ending.
    crlf = "\r\n" in original and ("\n" not in original or original.find("\r\n") == original.find("\n") - 1)
    positions = [0]
    index = 0
    while index < len(original):
        index += 2 if original[index:index + 2] == "\r\n" else 1
        positions.append(index)
    result = original
    for start, end, new in reversed(ranges):
        result = result[:positions[start]] + (new.replace("\n", "\r\n") if crlf else new) + result[positions[end]:]
    encoded = (b"\xef\xbb\xbf" if data.startswith(b"\xef\xbb\xbf") else b"") + result.encode("utf-8")
    diff = "".join(difflib.unified_diff(source.splitlines(keepends=True), updated.splitlines(keepends=True), fromfile="before", tofile="after"))
    return encoded, diff


def atomicWrite(path: Path, content: bytes, expected: bytes | None) -> None:
    """Serialize tool writes; detect external changes before the atomic replace."""
    with _fileLock(path):
        if snapshot(path) != expected:
            raise FileOperationError("File changed before writing; re-read and retry")
        path.parent.mkdir(parents=True, exist_ok=True)
        mode = stat.S_IMODE(path.stat().st_mode) if expected is not None else None
        fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        temporary = Path(name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            if mode is not None:
                temporary.chmod(mode)
            if snapshot(path) != expected:
                raise FileOperationError("File changed while preparing the write; re-read and retry")
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
