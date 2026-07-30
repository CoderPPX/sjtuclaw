"""Tests for per-context approval-mode persistence.

Each session/chat stores its own ``approval_mode`` in its JSON file and applies
it to the shared ApprovalManager on activation. Changing the mode via the
``/approval <mode>`` command (IntentExecutor) writes it back to the active
session/chat. Feishu chats default to ``full`` (unattended bot).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent.approval.ApprovalManager import ApprovalManager
from agent.chats.Chat import Chat
from agent.chats.ChatStore import ChatStore
from agent.sessions.Session import Session
from agent.sessions.SessionStore import SessionStore
from app.cli.app import SjtuclawApp
from app.runtime.commands.CommandModels import SetPermissionModeIntent
from app.runtime.commands.IntentExecutor import IntentExecutor
from gateway.ChatRouter import _toResponse as chatResponse
from gateway.SessionRouter import _toResponse as sessionResponse


# ── Store persistence ────────────────────────────────────────────────────────


def test_session_store_persists_approval_mode(tmp_path: Path) -> None:
    store = SessionStore(tmp_path)
    store.save(Session(session_id="s1", approval_mode="accept_edits"))
    loaded = store.load("s1")
    assert loaded.approval_mode == "accept_edits"


def test_session_store_legacy_default_is_ask(tmp_path: Path) -> None:
    # A session file written before approval_mode existed loads as "ask".
    (tmp_path / "s2.json").write_text(json.dumps({
        "session_id": "s2", "title": "Old", "workspace_path": "/tmp",
        "messages": [], "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00", "compacted_up_to": 0,
    }), encoding="utf-8")
    assert SessionStore(tmp_path).load("s2").approval_mode == "ask"


def test_chat_store_persists_approval_mode(tmp_path: Path) -> None:
    store = ChatStore(tmp_path)
    store.save(Chat(chat_id="c1", approval_mode="plan"))
    assert store.load("c1").approval_mode == "plan"


def test_chat_store_legacy_default_is_ask(tmp_path: Path) -> None:
    (tmp_path / "c2.json").write_text(json.dumps({
        "chat_id": "c2", "title": "Old", "messages": [],
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00", "compacted_up_to": 0,
    }), encoding="utf-8")
    assert ChatStore(tmp_path).load("c2").approval_mode == "ask"


def test_gateway_records_expose_context_approval_mode() -> None:
    session = Session(session_id="s1", approval_mode="accept_edits")
    chat = Chat(chat_id="c1", approval_mode="plan")

    assert sessionResponse(session).approval_mode == "accept_edits"
    assert chatResponse(chat).approval_mode == "plan"


# ── IntentExecutor per-context persistence ───────────────────────────────────


class _FakeSM:
    def __init__(self, sessions: dict) -> None:
        self._s = sessions
        self.saved: list[str] = []

    def loadOrGet(self, sid: str):
        return self._s.get(sid)

    def save(self, sid: str) -> bool:
        self.saved.append(sid)
        return sid in self._s


class _FakeCM:
    def __init__(self, chats: dict) -> None:
        self._c = chats
        self.saved: list[str] = []

    def loadOrGet(self, cid: str):
        return self._c.get(cid)

    def save(self, cid: str) -> bool:
        self.saved.append(cid)
        return cid in self._c


def test_set_permission_mode_persists_to_session() -> None:
    session = Session(session_id="s1", approval_mode="ask")
    sm = _FakeSM({"s1": session})
    am = ApprovalManager()
    ie = IntentExecutor(sm, chat_manager=None, approval_manager=am)
    outcome = ie.fulfill(SetPermissionModeIntent("full"), owner_id="s1", owner_type="session")
    assert outcome.kind == "result"
    assert session.approval_mode == "full"          # persisted on the context
    assert sm.saved == ["s1"]                        # context saved to disk
    assert am.permission_mode == "full"             # applied in-memory too


def test_set_permission_mode_persists_to_chat() -> None:
    chat = Chat(chat_id="c1", approval_mode="ask")
    cm = _FakeCM({"c1": chat})
    am = ApprovalManager()
    ie = IntentExecutor(None, chat_manager=cm, approval_manager=am)
    ie.fulfill(SetPermissionModeIntent("plan"), owner_id="c1", owner_type="chat")
    assert chat.approval_mode == "plan"
    assert cm.saved == ["c1"]
    assert am.permission_mode == "plan"


def test_set_permission_mode_without_owner_is_in_memory_only() -> None:
    # No active context: mode is applied in-memory but not persisted anywhere.
    am = ApprovalManager()
    ie = IntentExecutor(_FakeSM({}), chat_manager=_FakeCM({}), approval_manager=am)
    ie.fulfill(SetPermissionModeIntent("full"), owner_id=None, owner_type="session")
    assert am.permission_mode == "full"


def test_cli_applies_activated_session_approval_mode() -> None:
    app = SjtuclawApp.__new__(SjtuclawApp)
    app.approval_manager = ApprovalManager()

    app._apply_approval_mode("full")

    assert app.approval_manager.permission_mode == "full"


def test_cli_invalid_activated_mode_falls_back_to_ask() -> None:
    app = SjtuclawApp.__new__(SjtuclawApp)
    app.approval_manager = ApprovalManager()
    app.approval_manager.setPermissionMode("full")

    app._apply_approval_mode("invalid")

    assert app.approval_manager.permission_mode == "ask"
