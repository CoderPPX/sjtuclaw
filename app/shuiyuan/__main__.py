"""Entry point: python -m app.shuiyuan -- PyQt6 API key acquisition dialog."""

from __future__ import annotations

import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from PyQt6.QtWidgets import QApplication  # noqa: E402

from app.shuiyuan.ApiKeyDialog import ApiKeyDialog  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Shuiyuan API Key")
    dialog = ApiKeyDialog()
    dialog.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
