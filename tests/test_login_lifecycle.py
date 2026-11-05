"""Login orchestration with fake windows/cookies only; never open a web profile."""
from __future__ import annotations

import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app.webgui.SJTUAuthCapture import SJTUAuthCapture
from app.webgui.__main__ import DesktopApp, SJTULoginDialog


class _Signal:
    def __init__(self) -> None:
        self.callbacks: list = []
    def connect(self, callback) -> None:
        self.callbacks.append(callback)
    def emit(self, value: int) -> None:
        for callback in self.callbacks:
            callback(value)


class _Window:
    def __init__(self, site: str, *args, **kwargs) -> None:
        self._site = site
        self.finished = _Signal()
        self.visible = False
        self.raised = 0
        self.deleted = False
    def show(self) -> None:
        self.visible = True
    def showNormal(self) -> None:
        self.visible = True
    def raise_(self) -> None:
        self.raised += 1
    def activateWindow(self) -> None:
        pass
    def reject(self) -> None:
        self.visible = False
        self.finished.emit(0)
    def deleteLater(self) -> None:
        self.deleted = True


class LoginWindowTests(unittest.TestCase):
    def _app(self) -> SimpleNamespace:
        app = SimpleNamespace(_login_dialog=None, _auth_capture=Mock(), _profile=object())
        app._loginClosed = lambda dialog, site: DesktopApp._loginClosed(app, dialog, site)
        return app

    def test_close_reopen_raise_and_switch_site(self) -> None:
        app = self._app()
        with patch("app.webgui.__main__.SJTULoginDialog", _Window):
            DesktopApp.openLoginDialog(app, "jwxt")
            first = app._login_dialog
            DesktopApp.openLoginDialog(app, "jwxt")
            self.assertIs(app._login_dialog, first)
            self.assertEqual(first.raised, 2)
            first.reject()
            self.assertIsNone(app._login_dialog)
            self.assertTrue(first.deleted)
            DesktopApp.openLoginDialog(app, "jwxt")
            second = app._login_dialog
            self.assertIsNot(first, second)
            DesktopApp.openLoginDialog(app, "icourse")
            self.assertTrue(second.deleted)
            self.assertEqual(app._login_dialog._site, "icourse")
            DesktopApp.cancelLoginDialog(app, "jwxt")
            self.assertIsNotNone(app._login_dialog)
            DesktopApp.cancelLoginDialog(app, "icourse")
            self.assertIsNone(app._login_dialog)

    def test_finish_requests_check_and_does_not_accept_optimistically(self) -> None:
        dialog = SimpleNamespace(_site="jwxt", _finish=Mock(), _status=Mock(), _on_check=Mock(), accept=Mock())
        SJTULoginDialog._finishClicked(dialog)
        dialog._on_check.assert_called_once_with("jwxt", True)
        dialog._finish.setEnabled.assert_called_with(False)
        dialog.accept.assert_not_called()
        SJTULoginDialog.checkFinished(dialog, False)
        dialog._finish.setEnabled.assert_called_with(True)
        dialog._status.show.assert_called_once()
        dialog.accept.assert_not_called()


class LoginValidationTests(unittest.TestCase):
    def _capture(self) -> SJTUAuthCapture:
        obj = object.__new__(SJTUAuthCapture)
        obj._accumulated = {"jwxt": {"keepalive": "synthetic", "JSESSIONID": "synthetic"}}
        obj._active_site = "jwxt"
        obj._generations = {"jwxt": 1}
        obj._validating = {"jwxt"}
        obj._pending = set()
        obj._manual = {"jwxt"}
        obj.onSaved = Mock()
        obj.onChecked = Mock()
        obj._maybeReturnToApp = Mock()
        return obj

    def test_valid_unchanged_credentials_complete_explicit_login_without_rewrite(self) -> None:
        capture = self._capture()
        cookies = dict(capture._accumulated["jwxt"])
        config = SimpleNamespace(jwxt=SimpleNamespace(cookies=dict(cookies)))
        with patch("app.webgui.SJTUAuthCapture.loadSjtuConfig", return_value=config), patch("app.webgui.SJTUAuthCapture.updateSjtuConfig") as save:
            capture._validationFinished("jwxt", 1, cookies, True)
        save.assert_not_called()
        capture.onChecked.assert_called_once_with("jwxt", True)
        capture.onSaved.assert_called_once_with("jwxt")

    def test_failure_and_cancelled_checks_never_save_or_finish(self) -> None:
        for cancelled in (False, True):
            capture = self._capture()
            if cancelled:
                capture.cancelLogin("jwxt")
            with patch.object(capture, "_saveSession") as save:
                capture._validationFinished("jwxt", 1, dict(capture._accumulated["jwxt"]), cancelled)
            save.assert_not_called()
            capture.onSaved.assert_not_called()
            if not cancelled:
                capture.onChecked.assert_called_once_with("jwxt", False)

    def test_manual_finish_without_cookies_reports_failure(self) -> None:
        capture = self._capture()
        capture._accumulated["jwxt"] = {}
        with patch.object(capture, "_seedFromProfileStore"), patch.object(capture, "_queueValidation") as queue:
            capture.checkSession("jwxt", manual=True)
        queue.assert_not_called()
        capture.onChecked.assert_called_once_with("jwxt", False)
        capture.onSaved.assert_not_called()

    def test_manual_finish_reuses_inflight_check_for_the_same_snapshot(self) -> None:
        capture = self._capture()
        capture._pending.add("jwxt")
        with patch.object(capture, "_saveSession", return_value=True), patch.object(capture, "_queueValidation") as queue:
            capture._validationFinished("jwxt", 1, dict(capture._accumulated["jwxt"]), True)
        queue.assert_not_called()
        capture.onChecked.assert_called_once_with("jwxt", True)
        capture.onSaved.assert_called_once_with("jwxt")

    def test_changed_cookie_snapshot_requeues_instead_of_persisting_old_result(self) -> None:
        capture = self._capture()
        old = dict(capture._accumulated["jwxt"])
        capture._accumulated["jwxt"]["JSESSIONID"] = "synthetic-new"
        capture._pending.add("jwxt")
        with patch.object(capture, "_saveSession") as save, patch.object(capture, "_queueValidation") as queue:
            capture._validationFinished("jwxt", 1, old, True)
        save.assert_not_called()
        queue.assert_called_once_with("jwxt")
        capture.onSaved.assert_not_called()

    def test_icourse_finish_checks_liveness_instead_of_only_cookie_presence(self) -> None:
        from agent.integrations.sjtu.IcourseClient import IcourseError, probeIcourseSession
        with patch("agent.integrations.sjtu.IcourseClient.IcourseClient") as client:
            client.return_value.warmUp.return_value = True
            self.assertTrue(probeIcourseSession({"NTESSTUDYSI": "synthetic"}))
            client.return_value.close.assert_called_once()
            client.return_value.close.reset_mock()
            client.return_value.warmUp.side_effect = IcourseError("session_expired", "synthetic")
            self.assertFalse(probeIcourseSession({"NTESSTUDYSI": "synthetic"}))
            client.return_value.close.assert_called_once()

    def test_network_probe_runs_in_worker_before_gui_persistence(self) -> None:
        capture = self._capture()
        capture._validating.clear()
        started, release, delivered = threading.Event(), threading.Event(), threading.Event()
        results = []
        def probe(cookies):
            started.set()
            release.wait(2)
            return True
        def emit(*args):
            results.append(args)
            delivered.set()
        capture._relay = SimpleNamespace(completed=SimpleNamespace(emit=emit))
        recipe = SimpleNamespace(probe=probe)
        with patch("app.webgui.SJTUAuthCapture.CAPTURE_RECIPES", {"jwxt": recipe}), patch.object(capture, "_saveSession", return_value=True) as save:
            capture._queueValidation("jwxt")
            self.assertTrue(started.wait(1))
            self.assertFalse(delivered.is_set())
            save.assert_not_called()
            release.set()
            self.assertTrue(delivered.wait(2))
            save.assert_not_called()
            capture._validationFinished(*results[0])
            save.assert_called_once()
        capture.onSaved.assert_called_once_with("jwxt")
