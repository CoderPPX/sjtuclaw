"""Pet orchestrator: pet window + chat bubble + tray + settings + runtime.

Reuses the shared PydanticAI Chat runner. One workspace-free Chat is persisted in
``data/pet_chat.json``. The async runner runs on a QThread; streamed deltas are
emitted to the chat bubble. Pet settings (data/pet_settings.json) drive
always-on-top, start-in-tray, animation speed, and the pet's approval mode.
"""

from __future__ import annotations

import json
import asyncio
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QObject, QThread, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QApplication

from agent.runtime.StreamEvents import AssistantDeltaEvent
from agent.chats.ChatManager import ChatManager
from app.runtime import getApprovalManager, reloadModels
from app.pet.ChatBubble import ChatBubble
from app.pet.PetConfig import PetSettings, loadPetSettings, savePetSettings
from app.pet.PetWindow import PetWindow
from app.pet.SettingsDialog import SettingsDialog
from app.pet.TrayController import TrayController

PET_CHAT_FILE = Path("data/pet_chat.json")


class ChatWorker(QThread):
    """Run one agent turn on a background thread, streaming deltas."""

    delta = pyqtSignal(str)
    finished_ok = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, chat_id: str, text: str, pydantic_runner, scheduler_manager=None) -> None:
        super().__init__()
        self._chat_id = chat_id
        self._text = text
        self._pydantic_runner = pydantic_runner
        self._scheduler_manager = scheduler_manager

    def run(self) -> None:
        try:
            def on_event(ev: Any) -> None:
                if isinstance(ev, AssistantDeltaEvent) and ev.text:
                    self.delta.emit(ev.text)

            async def run() -> None:
                await self._pydantic_runner.runStream(
                    "chat", self._chat_id, self._text, on_event,
                )

            if self._scheduler_manager is not None:
                self._scheduler_manager.submitCoroutine(run()).result()
            else:
                asyncio.run(run())
            self.finished_ok.emit()
        except Exception as e:  # surface to the UI
            self.failed.emit(str(e))


class PetApp(QObject):
    def __init__(self, chat_manager: ChatManager, pydantic_runner, scheduler_manager=None) -> None:
        super().__init__()
        self._pydantic_runner = pydantic_runner
        self._scheduler_manager = scheduler_manager
        self._chat_manager = chat_manager
        self._chat_id: str = self._ensureChat()
        self._settings: PetSettings = loadPetSettings()

        try:
            getApprovalManager().setPermissionMode(self._settings.approval_mode)
        except Exception:
            pass

        self._window = PetWindow(on_click=self._toggleChat, on_menu_action=self._menu)
        self._window.setAlwaysOnTop(self._settings.always_on_top)
        self._window.setAnimationSpeed(self._settings.animation_speed)
        self._placeWindow()
        self._window.moved.connect(self._onPetMoved)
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

    def _ensureChat(self) -> str:
        chat_id: str | None = None
        if PET_CHAT_FILE.is_file():
            try:
                chat_id = json.loads(
                    PET_CHAT_FILE.read_text(encoding="utf-8")
                ).get("chat_id")
            except (OSError, ValueError, json.JSONDecodeError):
                chat_id = None
        if chat_id and self._chat_manager.loadOrGet(chat_id) is not None:
            return chat_id
        chat = self._chat_manager.new(title="桌宠对话")
        PET_CHAT_FILE.parent.mkdir(parents=True, exist_ok=True)
        PET_CHAT_FILE.write_text(
            json.dumps({"chat_id": chat.chatId}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return chat.chatId

    def _toggleChat(self) -> None:
        if self._chat.isVisible():
            self._chat.hide()
        else:
            try:
                geo = self._window.geometry()
                x = geo.x()
                # Keep the chat panel on-screen when the pet hugs the right edge.
                screen = QGuiApplication.primaryScreen()
                if screen is not None:
                    avail = screen.availableGeometry()
                    x = min(x, avail.right() - self._chat.width() - 12)
                self._chat.move(x, geo.y() + geo.height() + 6)
            except Exception:
                pass
            self._chat.show()
            self._chat.raise_()

    def _placeWindow(self) -> None:
        """Restore the saved pet position, or default to the top-right corner."""
        pos = self._settings.position
        if pos and len(pos) == 2:
            self._window.move(int(pos[0]), int(pos[1]))
            return
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        x = geo.right() - self._window.width() - 20
        y = geo.top() + 20
        self._window.move(x, y)

    def _onPetMoved(self, pos) -> None:
        """Persist the pet's position after a drag (top-right default otherwise)."""
        self._settings.position = [int(pos.x()), int(pos.y())]
        try:
            savePetSettings(self._settings)
        except Exception:
            pass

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
        self._worker = ChatWorker(
            self._chat_id,
            text,
            self._pydantic_runner,
            self._scheduler_manager,
        )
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
            chat = self._chat_manager.new(title="桌宠对话")
            self._chat_id = chat.chatId
            PET_CHAT_FILE.parent.mkdir(parents=True, exist_ok=True)
            PET_CHAT_FILE.write_text(
                json.dumps({"chat_id": chat.chatId}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            try:
                self._chat.clear()
            except Exception:
                pass
        elif action == "info":
            self._chat.appendUser(f"当前 chat: {self._chat_id[:8]}…")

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
            getApprovalManager().setPermissionMode(s.approvalMode)
        except Exception:
            pass

    def _quit(self) -> None:
        self._tray.shutdown()
        QApplication.quit()
