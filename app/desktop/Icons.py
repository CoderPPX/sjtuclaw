"""Application icon, rasterized from the bundled SVG for the tray and Dock.

Windows' Shell_NotifyIcon and the Linux SNI hosts pick a pixmap by requested
size from the QIcon set; handing them one large pixmap means each shell
downsamples it its own way, which is how tray icons end up blurry. Larger
representations are also needed for high-DPI task switchers and macOS Dock.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtGui import QIcon, QPixmap

ICON_SOURCE: Path = (
    Path(__file__).resolve().parent.parent / "webgui" / "openclaw.svg"
)
TRAY_SIZES: tuple[int, ...] = (16, 20, 22, 24, 32, 48, 64)
APPLICATION_SIZES: tuple[int, ...] = (*TRAY_SIZES, 128, 256, 512, 1024)


def applicationIcon() -> QIcon:
    icon = QIcon()
    if ICON_SOURCE.is_file():
        source = QIcon(str(ICON_SOURCE))
        for size in APPLICATION_SIZES:
            pixmap: QPixmap = source.pixmap(size, size)
            if not pixmap.isNull():
                icon.addPixmap(pixmap)
    if icon.isNull():
        import sys
        from app.desktop.Text import t
        print(t("desktop.iconMissing", path=str(ICON_SOURCE)), file=sys.stderr)
    return icon
