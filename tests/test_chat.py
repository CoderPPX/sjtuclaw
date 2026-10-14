"""Workspace-free Chat domain, runtime policy, Gateway, and Pet tests."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.runtime.StreamEvents import (  # noqa: E402
    ApprovalAutoApprovedEvent,
    ApprovalRequiredEvent,
)
from agent.providers.Errors import LLMError  # noqa: E402
from gateway.ChatRouter import createChatRouter  # noqa: E402
from gateway.GatewaySchemas import ChatRequest  # noqa: E402
from gateway.GatewayServer import createGatewayApp  # noqa: E402




























class ChatGatewayTest(unittest.TestCase):

    def test_request_requires_one_typed_owner(self) -> None:
        req = ChatRequest(chat_id="c1", message="hi")
        self.assertEqual(req.context_type, "chat")
        self.assertEqual(req.ownerId, "c1")
        with self.assertRaises(ValueError):
            ChatRequest(chat_id="c", session_id="s", message="bad")
        with self.assertRaises(ValueError):
            ChatRequest(chat_id="c", skill="course-report", message="bad")





if __name__ == "__main__":
    unittest.main(verbosity=2)
