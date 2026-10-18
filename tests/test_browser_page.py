"""Navigation policy without profiles, OS launches or real downloads."""
from __future__ import annotations

from pathlib import Path
from types import MethodType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PyQt6.QtCore import QUrl
from PyQt6.QtWebEngineCore import QWebEnginePage

from app.webgui.BrowserPage import AppWebPage, isWebUrl

LINK = QWebEnginePage.NavigationType.NavigationTypeLinkClicked
OTHER = QWebEnginePage.NavigationType.NavigationTypeOther
RELOAD = QWebEnginePage.NavigationType.NavigationTypeReload


def pageStub() -> SimpleNamespace:
    page = SimpleNamespace(
        _app_url=QUrl("http://127.0.0.1:8000/?entry=webgui"),
        _open_external=Mock(return_value=True), externalOpenFailed=Mock(),
        url=lambda:QUrl("http://127.0.0.1:8000/?entry=webgui"),
        download=Mock(), setZoomFactor=Mock(), _dialog_parent=None,
    )
    for name in ("_sameOrigin", "_appDocument", "_fileResource", "_downloadLink", "_openLink"):
        setattr(page, name, MethodType(getattr(AppWebPage, name), page))
    return page


class BrowserPagePolicyTest(unittest.TestCase):
    def test_user_web_links_open_external_and_never_replace_main_document(self):
        page = pageStub()
        for url in ("https://example.invalid/a?q=中文#part", "http://example.invalid/", "http://127.0.0.1:8000/other"):
            with self.subTest(url=url):
                self.assertFalse(AppWebPage.acceptNavigationRequest(page, QUrl(url), LINK, True))
                page._open_external.assert_called_with(QUrl(url))
        page.externalOpenFailed.emit.assert_not_called()

    def test_app_reload_and_auth_callback_work_but_script_redirects_are_blocked(self):
        page = pageStub()
        self.assertTrue(AppWebPage.acceptNavigationRequest(page, page._app_url, RELOAD, True))
        callback = QUrl("http://127.0.0.1:8000/?entry=webgui&auth=complete&site=jwxt")
        self.assertTrue(AppWebPage.acceptNavigationRequest(page, callback, OTHER, True))
        for url in ("https://example.invalid/", "http://127.0.0.1:9000/", "https://127.0.0.1:8000/", "http://127.0.0.1:8000/config/models", "http://127.0.0.1.evil.invalid:8000/"):
            self.assertFalse(AppWebPage.acceptNavigationRequest(page, QUrl(url), OTHER, True))
        page._open_external.assert_not_called()

    def test_anchor_and_preview_frame_do_not_leave_the_app(self):
        page = pageStub()
        anchor = QUrl("http://127.0.0.1:8000/?entry=webgui#section")
        self.assertTrue(AppWebPage.acceptNavigationRequest(page, anchor, LINK, True))
        self.assertTrue(AppWebPage.acceptNavigationRequest(page, QUrl("http://127.0.0.1:8000/attachments/synthetic?owner_type=chat&owner_id=test&inline=true"), OTHER, False))
        self.assertTrue(AppWebPage.acceptNavigationRequest(page, QUrl("about:blank"), OTHER, False))
        page._open_external.assert_not_called()
        external = QUrl("https://example.invalid/pdf-link")
        self.assertFalse(AppWebPage.acceptNavigationRequest(page, external, LINK, False))
        page._open_external.assert_called_once_with(external)

    def test_only_user_initiated_new_windows_open_and_custom_protocols_never_execute(self):
        page = pageStub()
        for initiated in (True, False):
            request = SimpleNamespace(isUserInitiated=lambda:initiated, requestedUrl=lambda:QUrl("https://example.invalid/new"))
            AppWebPage.handleNewWindow(page, request)
        page._open_external.assert_called_once_with(QUrl("https://example.invalid/new"))
        page._open_external.reset_mock()
        for url in ("file:///tmp/synthetic", "javascript:alert(1)", "mailto:synthetic@example.invalid", "data:text/html,hello", "custom-app:action", "https://user:pass@example.invalid/"):
            with self.subTest(url=url):
                self.assertFalse(isWebUrl(QUrl(url)))
                self.assertFalse(AppWebPage.acceptNavigationRequest(page, QUrl(url), LINK, True))
                AppWebPage.handleNewWindow(page, SimpleNamespace(isUserInitiated=lambda:True, requestedUrl=lambda:QUrl(url)))
        page._open_external.assert_not_called()

    def test_open_failure_is_reported_without_navigation_fallback(self):
        page = pageStub()
        for outcome in (False, RuntimeError("synthetic launcher failure")):
            page._open_external.reset_mock(side_effect=True)
            page.externalOpenFailed.reset_mock()
            if isinstance(outcome, Exception):
                page._open_external.side_effect = outcome
            else:
                page._open_external.return_value = outcome
            self.assertFalse(AppWebPage.acceptNavigationRequest(page, QUrl("https://example.invalid/"), LINK, True))
            page.externalOpenFailed.emit.assert_called_once_with()

    def test_registered_download_links_use_download_flow_not_default_browser(self):
        page = pageStub()
        for url in ("http://127.0.0.1:8000/downloads/synthetic", "http://127.0.0.1:8000/attachments/synthetic?owner_type=chat&owner_id=test"):
            self.assertFalse(AppWebPage.acceptNavigationRequest(page, QUrl(url), LINK, True))
            page.download.assert_called_with(QUrl(url))
        page._open_external.assert_not_called()
        # An explicit full-image link can still be viewed externally.
        image=QUrl("http://127.0.0.1:8000/attachments/synthetic?owner_id=test&inline=true")
        AppWebPage.handleNewWindow(page, SimpleNamespace(isUserInitiated=lambda:True, requestedUrl=lambda:image))
        page._open_external.assert_called_once_with(image)

    def test_main_page_zoom_is_reset(self):
        page = pageStub()
        AppWebPage._restoreZoom(page, 1.25)
        page.setZoomFactor.assert_called_once_with(1.0)
        page.setZoomFactor.reset_mock()
        AppWebPage._restoreZoom(page, 1.0)
        page.setZoomFactor.assert_not_called()


class BrowserDownloadPolicyTest(unittest.TestCase):
    def request(self, page, url):
        request = Mock()
        request.page.return_value=page
        request.url.return_value=QUrl(url)
        request.suggestedFileName.return_value="../../synthetic.pdf"
        return request

    def test_native_save_uses_selected_path_and_preserves_downloads_and_pdf_toolbar(self):
        page=pageStub()
        for url in ("http://127.0.0.1:8000/downloads/synthetic", "http://127.0.0.1:8000/attachments/synthetic?inline=true"):
            request=self.request(page,url)
            with patch("app.webgui.BrowserPage.QStandardPaths.writableLocation",return_value="/tmp"), patch("app.webgui.BrowserPage.QFileDialog.getSaveFileName",return_value=("/tmp/chosen/synthetic.pdf","")):
                AppWebPage.handleDownload(page,request)
            request.setDownloadDirectory.assert_called_once_with(str(Path("/tmp/chosen")))
            request.setDownloadFileName.assert_called_once_with("synthetic.pdf")
            request.accept.assert_called_once()

    def test_cancel_and_unregistered_resources_do_not_download(self):
        page=pageStub()
        request=self.request(page,"http://127.0.0.1:8000/downloads/synthetic")
        with patch("app.webgui.BrowserPage.QStandardPaths.writableLocation",return_value="/tmp"), patch("app.webgui.BrowserPage.QFileDialog.getSaveFileName",return_value=("","")):
            AppWebPage.handleDownload(page,request)
        request.cancel.assert_called_once()
        request.accept.assert_not_called()
        for url in ("https://example.invalid/file", "http://127.0.0.1:9000/downloads/synthetic", "http://127.0.0.1:8000/config/models"):
            request=self.request(page,url)
            AppWebPage.handleDownload(page,request)
            request.cancel.assert_called_once()
            request.accept.assert_not_called()
        other_page=object()
        request=self.request(other_page,"https://example.invalid/login-download")
        AppWebPage.handleDownload(page,request)
        request.cancel.assert_not_called()
        request.accept.assert_not_called()
