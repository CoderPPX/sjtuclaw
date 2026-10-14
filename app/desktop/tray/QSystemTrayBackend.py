"""The one real tray implementation: Qt's QSystemTrayIcon.

Qt already abstracts the platform notification area underneath it - Status
Notifier Item (D-Bus) on Linux, Shell_NotifyIcon on Windows, NSStatusItem on
macOS - so per-platform subclasses would only differ in the name they report and
the hint they print when no tray exists. Those differences are data, supplied by
``Factory``, not classes.

The menu lives in one ``QMenu`` for the lifetime of the icon; see
``syncTrayMenu`` for why replacing it silently kills every menu item.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Sequence

from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon

from app.desktop.tray.TrayBackend import (
    TrayBackend,
    TrayEntry,
    TrayItem,
    TraySeparator,
)


@dataclass
class MenuState:
    """The entries a ``QMenu`` currently mirrors, plus their Qt handles.

    ``entries`` is read when an action fires, so a callback can be swapped by
    updating the list instead of reconnecting signals.
    """

    entries: list[TrayEntry] = field(default_factory=list)
    actions: list[QAction] = field(default_factory=list)


def _trigger(state: MenuState, index: int) -> None:
    entry = state.entries[index]
    if isinstance(entry, TrayItem) and entry.on_trigger is not None:
        entry.on_trigger()


def syncTrayMenu(menu: QMenu, state: MenuState, entries: Sequence[TrayEntry]) -> None:
    """Make ``menu`` show ``entries`` without replacing the menu or its actions.

    A StatusNotifierItem menu is exported over D-Bus with ids Qt hands out as
    actions are created. Swapping in a fresh ``QMenu`` renumbers them and Qt does
    not emit ``LayoutUpdated``, so the shell keeps clicking the ids of the first
    export and every item - 退出 included - stops responding while still showing
    the right labels. Items are therefore only ever appended or dropped from the
    tail, which leaves existing ids untouched.
    """
    wanted = list(entries)
    overlap = min(len(wanted), len(state.entries))
    if ([type(e) for e in wanted[:overlap]]
            != [type(e) for e in state.entries[:overlap]]):
        # An item turned into a separator or the other way around. No host we
        # ship does this; renumbering beats keeping the wrong widget.
        menu.clear()
        state.entries = []
        state.actions = []
    while len(state.actions) > len(wanted):
        state.actions.pop()
        state.entries.pop()
        menu.removeAction(menu.actions()[-1])
    while len(state.actions) < len(wanted):
        index = len(state.actions)
        entry = wanted[index]
        action = (menu.addSeparator() if isinstance(entry, TraySeparator)
                  else menu.addAction(entry.label))
        if not isinstance(entry, TraySeparator):
            action.setCheckable(entry.checkable)
            action.triggered.connect(lambda _=False, i=index: _trigger(state, i))
        state.actions.append(action)
        state.entries.append(entry)
    for action, entry in zip(state.actions, wanted):
        if isinstance(entry, TraySeparator):
            continue
        action.setText(entry.label)
        action.setEnabled(entry.enabled)
        if entry.checkable:
            action.setChecked(entry.checked)
    state.entries = wanted


class QSystemTrayBackend(TrayBackend):
    def __init__(self, name: str, unavailable_hint_key: str = "") -> None:
        self._name = name
        self._unavailable_hint_key = unavailable_hint_key
        self._tray: QSystemTrayIcon | None = None
        self._menu: QMenu | None = None
        self._state = MenuState()
        self._on_activate: Callable[[], None] | None = None

    @property
    def name(self) -> str:
        return self._name

    @property
    def unavailableHintKey(self) -> str:
        return self._unavailable_hint_key

    def isAvailable(self) -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def start(
        self,
        icon: QIcon,
        tooltip: str,
        menu: Sequence[TrayEntry],
        on_activate: Callable[[], None] | None = None,
    ) -> None:
        self._on_activate = on_activate
        tray = QSystemTrayIcon(icon)
        tray.setToolTip(tooltip)
        tray.activated.connect(self._onActivated)
        # setContextMenu takes C++ ownership, so this menu is created once and
        # only ever updated in place.
        self._menu = QMenu()
        tray.setContextMenu(self._menu)
        self._tray = tray
        self.setMenu(menu)
        tray.show()

    def setMenu(self, menu: Sequence[TrayEntry]) -> None:
        if self._menu is not None:
            syncTrayMenu(self._menu, self._state, menu)

    def setTooltip(self, tooltip: str) -> None:
        if self._tray is not None:
            self._tray.setToolTip(tooltip)

    def showMessage(self, title: str, body: str) -> None:
        if self._tray is None or not QSystemTrayIcon.supportsMessages():
            return
        self._tray.showMessage(
            title, body, QSystemTrayIcon.MessageIcon.Information, 3000
        )

    def shutdown(self) -> None:
        if self._tray is not None:
            self._tray.hide()
        self._tray = None
        self._menu = None
        self._state = MenuState()

    def _onActivated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if self._on_activate is None:
            return
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._on_activate()
