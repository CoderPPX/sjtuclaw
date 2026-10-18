"""Associate running Qt windows with SJTUClaw on each desktop platform.

Windows needs its process AppUserModelID before any UI is created. Linux
shells need a matching desktop entry as well as the Qt application ID; the
entry uses the current interpreter and data directory when launched again.
Qt's global application icon also updates the native macOS Dock icon.
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from PyQt6.QtCore import QStandardPaths
from PyQt6.QtWidgets import QApplication

from app.desktop.Icons import ICON_SOURCE, applicationIcon

APP_NAME = "SJTUClaw"
APP_ID = "org.sjtuclaw.SJTUClaw"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
_LOG = logging.getLogger(__name__)


def desktopArguments(argv: Sequence[str]) -> list[str]:
    """Give X11 a stable resource name without changing Python's sys.argv."""
    return ["sjtuclaw", *argv[1:]]


def prepareDesktopIdentity() -> None:
    """Set Windows taskbar grouping before QApplication or error dialogs."""
    if sys.platform != "win32":
        return
    try:
        shell = ctypes.WinDLL("shell32", use_last_error=True)
        setter = shell.SetCurrentProcessExplicitAppUserModelID
        setter.argtypes = [ctypes.c_wchar_p]
        setter.restype = ctypes.c_int32
        result = setter(APP_ID)
        if result != 0:
            raise OSError(f"AppUserModelID HRESULT 0x{result & 0xffffffff:08x}")
    except (AttributeError, OSError) as exc:
        _LOG.warning("Could not set SJTUClaw taskbar identity: %s", exc)


def _desktopString(value: str) -> str:
    """Escape a Desktop Entry string value, without shell interpretation."""
    return (value.replace("\\", "\\\\").replace("\n", "\\n")
            .replace("\r", "\\r").replace("\t", "\\t"))


def _execArgument(value: str) -> str:
    # Exec arguments have a second quoting layer after Desktop Entry string
    # escapes. Literal percent signs must not be interpreted as field codes.
    quoted = value.replace("%", "%%")
    for character in ("\\", '"', "`", "$"):
        quoted = quoted.replace(character, "\\" + character)
    return '"' + quoted + '"'


def _writeChanged(path: Path, content: bytes) -> None:
    """Atomically update our own entry/icon, leaving an unchanged file alone."""
    if path.is_symlink():
        raise OSError(f"Refusing to replace a symlink: {path}")
    try:
        if path.read_bytes() == content:
            return
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        temporary.chmod(0o644)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def ensureLinuxDesktopEntry(
    data_home: Path | None = None,
    *,
    executable: Path | None = None,
    working_directory: Path | None = None,
) -> Path:
    """Register one per-user launcher that GNOME/KDE can match to windows."""
    if data_home is None:
        location = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.GenericDataLocation,
        )
        if not location:
            raise OSError("No writable desktop data location")
        data_home = Path(location)
    data_home = data_home.absolute()
    # Resolving a venv interpreter symlink would silently switch this launcher
    # to the system Python and lose its installed dependencies.
    python = (executable or Path(sys.executable)).absolute()
    working = (working_directory or Path.cwd()).absolute()
    entry = data_home / "applications" / f"{APP_ID}.desktop"
    icon = data_home / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"
    _writeChanged(icon, ICON_SOURCE.read_bytes())
    # Script mode inserts PROJECT_ROOT into sys.path, so relaunching keeps the
    # same config/data directory even if it is outside the source checkout.
    # GIO validates the executable before expanding literal %% escapes. Keep
    # that executable constant so checkout/interpreter paths containing % or
    # = still work. The shell program is constant; paths are positional args,
    # never shell code. exec preserves the application's process identity.
    command = " ".join(_execArgument(str(arg)) for arg in (
        "/bin/sh", "-c", 'exec "$@"', APP_NAME,
        python, PROJECT_ROOT / "app" / "webgui" / "__main__.py",
    ))
    contents = "\n".join((
        "[Desktop Entry]",
        "Type=Application",
        f"Name={APP_NAME}",
        f"Exec={_desktopString(command)}",
        f"Path={_desktopString(str(working))}",
        f"Icon={_desktopString(str(icon))}",
        "Terminal=false",
        "Categories=Utility;Education;",
        f"StartupWMClass={APP_NAME}",
        "",
    ))
    _writeChanged(entry, contents.encode("utf-8"))
    return entry


def configureDesktopApplication(app: QApplication) -> None:
    """Set the application-wide icon before any windows are constructed."""
    # Keep this name unchanged: Qt WebEngine's existing persistent profile is
    # rooted in the application name, independently of the shell's APP_ID.
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(applicationIcon())
    if sys.platform.startswith("linux"):
        try:
            ensureLinuxDesktopEntry()
        except OSError as exc:
            _LOG.warning("Could not register SJTUClaw desktop entry: %s", exc)
