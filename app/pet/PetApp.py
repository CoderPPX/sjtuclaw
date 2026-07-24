"""Pet orchestrator: pet window + chat bubble + tray + settings + runtime.

Reuses the shared AgentRuntime. One session is created and persisted
(data/pet_session.json). runStream runs on a QThread; streamed deltas are
emitted to the chat bubble. Pet settings (data/pet_settings.json) drive
always-on-top, start-in-tray, animation speed, and the pet's approval mode.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QObject, QThread, pyqtSignal
from PyQt6.QtWidgets import QApplication

from agent.runtime.AgentRuntime import AgentRuntime
from agent.runtime.StreamEvents import AssistantDeltaEvent
from agent.sessions.SessionManager import SessionManager
from app.runtime import getApprovalManager, reloadModels
from app.pet.ChatBubble import ChatBubble
from app.pet.PetConfig import PetSettings, loadPetSettings
from app.pet.PetWindow import PetWindow
from app.pet.SettingsDialog import SettingsDialog
from app.pet.TrayController import TrayController

PET_SESSION_FILE = Path("data/pet_session.json")
PET_WORKSPACE = "data/pet_workspace"


class ChatWorker(QThread):
    """Run one agent turn on a background thread, streaming deltas."""

    delta = pyqtSignal(str)
    finished_ok = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, runtime: AgentRuntime, session_id: str, text: str) -> None:
        super().__init__()
        self._runtime = runtime
        self._session_id = session_id
        self._text = text

    def run(self) -> None:
        try:
            def on_event(ev: Any) -> None:
                if isinstance(ev, AssistantDeltaEvent) and ev.text:
                    self.delta.emit(ev.text)

            self._runtime.runStream(self._session_id, self._text, on_event)
            self.finished_ok.emit()
        except Exception as e:  # surface to the UI
            self.failed.emit(str(e))


class PetApp(QObject):
    def __init__(self, runtime: AgentRuntime, session_manager: SessionManager) -> None:
        super().__init__()
        self._runtime = runtime
        self._session_manager = session_manager
        self._session_id: str = self._ensureSession()
        self._settings: PetSettings = loadPetSettings()

        try:
            getApprovalManager().setPermissionMode(self._settings.approval_mode)
        except Exception:
            pass

        self._window = PetWindow(on_click=self._toggleChat, on_menu_action=self._menu)
        self._window.setAlwaysOnTop(self._settings.always_on_top)
        self._window.setAnimationSpeed(self._settings.animation_speed)
        self._chat = ChatBubble(on_send=self._send)
        self._worker: ChatWorker | None = None

        self._tray = TrayController(
            on_toggle=self._togglePet,
            on_settings=self._openSettings,
            on_quit=self._quit,
        )

        if self._settings.start_in_tray and self._tray.available:
            self._window.hide()
            self._tray.updateVisibility(False)
        else:
            self._window.show()
            self._tray.updateVisibility(True)

    def _ensureSession(self) -> str:
        sid: str | None = None
        if PET_SESSION_FILE.is_file():
            try:
                sid = json.loads(PET_SESSION_FILE.read_text(encoding="utf-8")).get("session_id")
            except (OSError, ValueError, json.JSONDecodeError):
                sid = None
        if sid and self._session_manager.loadOrGet(sid) is not None:
            return sid
        Path(PET_WORKSPACE).mkdir(parents=True, exist_ok=True)
        session = self._session_manager.new(workspace_path=PET_WORKSPACE, title="桌宠会话")
        PET_SESSION_FILE.write_text(
            json.dumps({"session_id": session.session_id}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return session.session_id

    def _toggleChat(self) -> None:
        if self._chat.isVisible():
            self._chat.hide()
        else:
            try:
                geo = self._window.geometry()
                self._chat.move(geo.x(), geo.y() + geo.height() + 6)
            except Exception:
                pass
            self._chat.show()
            self._chat.raise_()

    def _togglePet(self) -> None:
        visible = not self._window.isVisible()
        self._window.setVisible(visible)
        if not visible and self._chat.isVisible():
            self._chat.hide()
        self._tray.updateVisibility(visible)

    def _send(self, text: str) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._window.setStatus("thinking")
        self._worker = ChatWorker(self._runtime, self._session_id, text)
        self._worker.delta.connect(self._chat.appendDelta)
        self._worker.finished_ok.connect(self._onDone)
        self._worker.failed.connect(self._chat.appendError)
        self._worker.start()

    def _onDone(self) -> None:
        self._chat.finishTurn()
        self._window.setStatus("idle")

    def _menu(self, action: str) -> None:
        if action == "quit":
            self._quit()
        elif action == "settings":
            self._openSettings()
        elif action == "new":
            Path(PET_WORKSPACE).mkdir(parents=True, exist_ok=True)
            session = self._session_manager.new(workspace_path=PET_WORKSPACE, title="桌宠会话")
            self._session_id = session.session_id
            PET_SESSION_FILE.write_text(
                json.dumps({"session_id": session.session_id}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            try:
                self._chat._output.clear()
            except Exception:
                pass
        elif action == "info":
            self._chat.appendUser(f"当前 session: {self._session_id[:8]}…")

    def _openSettings(self) -> None:
        dlg = SettingsDialog(
            getApprovalManager(), reloadModels,
            on_pet_applied=self._applyPet, parent=self._window,
        )
        dlg.exec()

    def _applyPet(self, s: PetSettings) -> None:
        self._settings = s
        self._window.setAlwaysOnTop(s.always_on_top)
        self._window.setAnimationSpeed(s.animation_speed)
        try:
            getApprovalManager().setPermissionMode(s.approval_mode)
        except Exception:
            pass

    def _quit(self) -> None:
        self._tray.shutdown()
        QApplication.quit()
