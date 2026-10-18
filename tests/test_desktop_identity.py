"""Desktop identity uses temporary launchers and Qt's offscreen platform."""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QWidget

from app.desktop import Identity
from app.desktop.Icons import ICON_SOURCE, applicationIcon


class DesktopIdentityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["desktop-identity-test"])

    def test_application_icon_has_dock_and_high_dpi_representations(self) -> None:
        icon = applicationIcon()
        self.assertFalse(icon.isNull())
        self.assertIn(1024, [size.width() for size in icon.availableSizes()])
        for size in (16, 32, 64, 256, 512, 1024):
            pixmap = icon.pixmap(size, size)
            self.assertEqual((pixmap.width(), pixmap.height()), (size, size))
            self.assertGreater(pixmap.toImage().pixelColor(size // 2, size // 2).alpha(), 0)

    def test_global_icon_is_inherited_by_windows_and_preserves_profile_name(self) -> None:
        previous = (self.app.applicationName(), self.app.applicationDisplayName(),
                    self.app.desktopFileName(), self.app.windowIcon())
        try:
            with mock.patch.object(Identity, "ensureLinuxDesktopEntry"):
                Identity.configureDesktopApplication(self.app)
            window = QWidget()
            self.assertFalse(window.windowIcon().isNull())
            self.assertEqual(window.windowIcon().cacheKey(), self.app.windowIcon().cacheKey())
            self.assertEqual(self.app.applicationName(), "SJTUClaw")
            self.assertEqual(self.app.desktopFileName(), Identity.APP_ID)
            window.close()
        finally:
            self.app.setApplicationName(previous[0])
            self.app.setApplicationDisplayName(previous[1])
            self.app.setDesktopFileName(previous[2])
            self.app.setWindowIcon(previous[3])

    @unittest.skipIf(sys.platform == "win32", "Launcher quoting uses POSIX filenames")
    def test_linux_launcher_is_valid_idempotent_and_retains_venv_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / 'project with spaces 100% "quoted" $value `literal`' / "bin" / "python"
            executable.parent.mkdir(parents=True)
            if sys.platform != "win32":
                executable.symlink_to(sys.executable)
            else:
                executable.touch()
            working = root / "workspace"
            working.mkdir()
            entry = Identity.ensureLinuxDesktopEntry(
                root / "data", executable=executable, working_directory=working,
            )
            content = entry.read_text(encoding="utf-8")
            self.assertEqual(entry.name, Identity.APP_ID + ".desktop")
            self.assertIn("StartupWMClass=SJTUClaw\n", content)
            self.assertIn("100%%", content)
            self.assertIn("Path=" + Identity._desktopString(str(working)), content)
            self.assertIn('\\\\"quoted\\\\"', content)
            self.assertNotIn("Terminal=true", content)
            icon = root / "data/icons/hicolor/scalable/apps" / (Identity.APP_ID + ".svg")
            self.assertEqual(icon.read_bytes(), ICON_SOURCE.read_bytes())
            stamp = entry.stat().st_mtime_ns
            Identity.ensureLinuxDesktopEntry(
                root / "data", executable=executable, working_directory=working,
            )
            self.assertEqual(entry.stat().st_mtime_ns, stamp)
            if validator := shutil.which("desktop-file-validate"):
                result = subprocess.run([validator, str(entry)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_linux_registration_uses_xdg_location_and_updates_launch_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with mock.patch.object(Identity.QStandardPaths, "writableLocation", return_value=str(root)):
                entry = Identity.ensureLinuxDesktopEntry(executable=root / "python-one")
                Identity.ensureLinuxDesktopEntry(executable=root / "python-two")
            self.assertNotIn("python-one", entry.read_text())
            self.assertIn("python-two", entry.read_text())
            self.assertEqual(len(list((root / "applications").glob("*.desktop"))), 1)

    @unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("gio"), "Needs Linux GIO")
    def test_gnome_launcher_preserves_literal_paths_and_working_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / 'space 100% = "quoted" $value `literal` \\ folder'
            folder.mkdir()
            stub = folder / "python"
            args_file, cwd_file = root / "arguments", root / "working-directory"
            stub.write_text(
                '#!/bin/sh\nprintf \'%s\\n\' "$@" > ' + shlex.quote(str(args_file))
                + "\npwd > " + shlex.quote(str(cwd_file)) + "\n",
                encoding="utf-8",
            )
            stub.chmod(0o755)
            working = root / "working"
            working.mkdir()
            entry = Identity.ensureLinuxDesktopEntry(root / "data", executable=stub, working_directory=working)
            result = subprocess.run(
                [shutil.which("gio"), "launch", str(entry)],
                env={"PATH": os.defpath, "XDG_DATA_HOME": str(root / "data"),
                     "XDG_CONFIG_HOME": str(root / "config"), "XDG_CACHE_HOME": str(root / "cache"),
                     "DBUS_SESSION_BUS_ADDRESS": "disabled:"},
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            for _ in range(100):
                if cwd_file.exists() and args_file.exists():
                    break
                time.sleep(.02)
            self.assertEqual(args_file.read_text(), str(Identity.PROJECT_ROOT / "app/webgui/__main__.py") + "\n")
            self.assertEqual(cwd_file.read_text().strip(), str(working))

    def test_atomic_failure_preserves_existing_file_and_removes_temporary(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "owned.desktop"
            path.write_bytes(b"previous")
            with mock.patch.object(Identity.os, "replace", side_effect=OSError("synthetic")):
                with self.assertRaises(OSError):
                    Identity._writeChanged(path, b"new")
            self.assertEqual(path.read_bytes(), b"previous")
            self.assertEqual(list(root.iterdir()), [path])

    @unittest.skipIf(sys.platform == "win32", "Symlink creation may require extra Windows privileges")
    def test_registration_does_not_replace_symlink_targets(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "original"
            original.write_bytes(b"keep")
            alias = root / "icon.svg"
            alias.symlink_to(original)
            with self.assertRaises(OSError):
                Identity._writeChanged(alias, b"changed")
            self.assertEqual(original.read_bytes(), b"keep")
            self.assertTrue(alias.is_symlink())

    def test_windows_process_identity_uses_unicode_api_without_qt_windows(self) -> None:
        shell = mock.Mock()
        setter = shell.SetCurrentProcessExplicitAppUserModelID
        setter.return_value = 0
        with mock.patch.object(Identity.sys, "platform", "win32"), \
             mock.patch.object(ctypes, "WinDLL", return_value=shell, create=True):
            Identity.prepareDesktopIdentity()
        setter.assert_called_once_with(Identity.APP_ID)
        self.assertEqual(setter.argtypes, [ctypes.c_wchar_p])
        self.assertIs(setter.restype, ctypes.c_int32)

    def test_native_registration_failure_does_not_stop_application(self) -> None:
        shell = mock.Mock()
        shell.SetCurrentProcessExplicitAppUserModelID.return_value = -1
        with mock.patch.object(Identity.sys, "platform", "win32"), \
             mock.patch.object(ctypes, "WinDLL", return_value=shell, create=True), \
             self.assertLogs(Identity.__name__, level="WARNING"):
            Identity.prepareDesktopIdentity()
        app = mock.Mock()
        with mock.patch.object(Identity.sys, "platform", "linux"), \
             mock.patch.object(Identity, "ensureLinuxDesktopEntry", side_effect=OSError("synthetic")), \
             self.assertLogs(Identity.__name__, level="WARNING"):
            Identity.configureDesktopApplication(app)
        app.setWindowIcon.assert_called_once()

    def test_macos_uses_global_qt_icon_without_linux_registration(self) -> None:
        app = mock.Mock()
        with mock.patch.object(Identity.sys, "platform", "darwin"), \
             mock.patch.object(Identity, "ensureLinuxDesktopEntry") as register:
            Identity.configureDesktopApplication(app)
        register.assert_not_called()
        self.assertFalse(app.setWindowIcon.call_args.args[0].isNull())

    def test_x11_arguments_are_stable_and_do_not_mutate_python_arguments(self) -> None:
        original = ["/synthetic/path/__main__.py", "-platform", "xcb"]
        self.assertEqual(Identity.desktopArguments(original), ["sjtuclaw", "-platform", "xcb"])
        self.assertEqual(original[0], "/synthetic/path/__main__.py")


if __name__ == "__main__":
    unittest.main()
