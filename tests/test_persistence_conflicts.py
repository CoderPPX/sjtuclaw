"""Phase 0 characterization tests for persistence consistency."""

from __future__ import annotations

from contextlib import contextmanager
import importlib
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.persistence import atomicWriteText  # noqa: E402




class AtomicWriteTextTest(unittest.TestCase):
    def test_parallel_writers_never_publish_a_partial_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            path = directory / "system_prompt.md"
            payloads = [f"worker {i}\n" + ("x" * 4096 + "\n") * 64 for i in range(8)]
            errors: list[BaseException] = []

            def write(payload: str) -> None:
                try:
                    atomicWriteText(path, payload)
                except BaseException as error:  # surfaced by the assertion below
                    errors.append(error)

            threads = [threading.Thread(target=write, args=(payload,))
                       for payload in payloads]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

            self.assertEqual(errors, [])
            self.assertIn(path.read_text(encoding="utf-8"), payloads)
            self.assertEqual([p.name for p in directory.iterdir()], ["system_prompt.md"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
