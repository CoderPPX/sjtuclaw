"""Phase 0 characterization tests for Gateway concurrency boundaries.

The expected failures describe bugs in the current implementation. They are
kept as explicit gates for the future PydanticAI backend and must be removed
or converted to normal passing tests when the corresponding behavior changes.
"""

from __future__ import annotations

import ast
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from gateway.ChatRouter import createChatRouter  # noqa: E402


def _nested_function(source: str, name: str) -> ast.AsyncFunctionDef:
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef) and node.name == name:
            return node
    raise AssertionError(f"async function {name!r} not found")


def _attribute_calls(node: ast.AST, names: set[str]) -> list[str]:
    found: list[str] = []
    for child in ast.walk(node):
        if not isinstance(child, ast.Call):
            continue
        if isinstance(child.func, ast.Attribute) and child.func.attr in names:
            found.append(child.func.attr)
    return found


class GatewayImplementationCharacterizationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = (
            _PROJECT_ROOT / "gateway" / "GatewayServer.py"
        ).read_text(encoding="utf-8")

    def test_non_stream_chat_route_does_not_call_sync_runtime_directly(self) -> None:
        """The production route must use the async PydanticAI runner."""
        route = _nested_function(self.source, "chat")
        self.assertEqual(
            _attribute_calls(route, {"run", "runChat"}),
            [],
            "async /chat currently invokes synchronous AgentRuntime directly",
        )

    def test_stream_route_does_not_create_per_request_worker_thread(self) -> None:
        """The production route must consume an async event stream directly."""
        route = _nested_function(self.source, "chatStream")
        thread_calls = []
        for child in ast.walk(route):
            if not isinstance(child, ast.Call):
                continue
            if (
                isinstance(child.func, ast.Attribute)
                and child.func.attr == "Thread"
            ):
                thread_calls.append(child)
        self.assertEqual(
            thread_calls,
            [],
            "current /chat/stream creates a daemon thread per request",
        )




if __name__ == "__main__":
    unittest.main(verbosity=2)
