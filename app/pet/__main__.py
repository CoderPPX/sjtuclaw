"""SJTUClaw desktop pet entry point. Run with ``python -m app.pet``.

A standalone PyQt6 app: a frameless transparent always-on-top mascot that
floats on the KDE Plasma desktop. Click to open a chat bubble; the pet reuses
the shared AgentRuntime (same session/tool/multimodal stack as the other
entry points). Approvals run in unattended auto-approve mode (v1).
"""

from __future__ import annotations

import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from PyQt6.QtWidgets import QApplication  # noqa: E402

from app.runtime import (  # noqa: E402
    buildRuntime, getRuntime, getSessionManager,
)
from app.pet.PetApp import PetApp  # noqa: E402


def main() -> int:
    buildRuntime(interactive=False)
    # Approval mode is applied by PetApp from pet_settings.json (default full /
    # unattended - the pet has no approval UI).

    app = QApplication(sys.argv)
    app.setApplicationName("SJTUClaw Pet")
    PetApp(getRuntime(), getSessionManager())
    print("SJTUClaw 桌宠已启动。单击角色打开聊天，右键或托盘菜单可设置/退出。", file=sys.stderr)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
