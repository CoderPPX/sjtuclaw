"""SJTUClaw desktop pet entry point. Run with ``python -m app.pet``.

A standalone PyQt6 app: a frameless transparent always-on-top mascot that
floats on the KDE Plasma desktop. Click to open a chat bubble; the pet uses
the shared workspace-free Chat runtime. Approvals follow the pet setting.
"""

from __future__ import annotations

import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from PyQt6.QtWidgets import QApplication  # noqa: E402

from app.runtime import (  # noqa: E402
    buildRuntime, getChatManager, getPydanticRunner, getSchedulerManager,
)
from app.pet.Theme import appFont, globalQss, setTheme  # noqa: E402
from app.pet.PetConfig import loadPetSettings  # noqa: E402


def main() -> int:
    buildRuntime(interactive=False)
    scheduler_manager = getSchedulerManager()
    scheduler_manager.startStandaloneLoop()
    # Apply the configured theme BEFORE importing PetApp/ChatBubble: those
    # modules bind Theme's colour constants at import time, so the palette must
    # be selected first. Theme changes apply on next launch. Default is light.
    setTheme(loadPetSettings().theme)
    from app.pet.PetApp import PetApp  # noqa: E402

    app = QApplication(sys.argv)
    app.setApplicationName("SJTUClaw Pet")
    app.setFont(appFont())
    app.setStyleSheet(globalQss())
    PetApp(getChatManager(), getPydanticRunner(), scheduler_manager)
    print("SJTUClaw 桌宠已启动。单击角色打开聊天，右键或托盘菜单可设置/退出。", file=sys.stderr)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
