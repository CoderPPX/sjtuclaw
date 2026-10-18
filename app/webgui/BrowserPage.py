"""Desktop main-page navigation; login pages keep their independent policy."""
from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QStandardPaths, QUrl, QUrlQuery, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QFileDialog, QWidget
from PyQt6.QtWebEngineCore import (
    QWebEngineDownloadRequest, QWebEngineNewWindowRequest, QWebEnginePage,
    QWebEngineProfile, QWebEngineScript, QWebEngineSettings,
)

from app.desktop.Text import t


# Main frame only: PDF preview frames and the separate SSO page retain their
# own controls. This intercepts browser zoom before its default action.
MAIN_PAGE_GUARD_SCRIPT = r"""
(() => {
  window.addEventListener('click', event => {
    if (event.isTrusted) return;
    const link = event.target?.closest?.('a[href]');
    if (!link) return;
    const url = new URL(link.href, location.href);
    const file = url.origin === location.origin && /^\/(attachments|downloads)\/[^/]+$/.test(url.pathname);
    const anchor = url.origin === location.origin && url.pathname === location.pathname
      && url.search === location.search && url.hash;
    if (!file && !anchor) { event.preventDefault(); event.stopPropagation(); }
  }, true);
  window.addEventListener('wheel', event => {
    if (event.ctrlKey || event.metaKey) event.preventDefault();
  }, {capture: true, passive: false});
  window.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && ['+', '=', '-', '_', '0'].includes(event.key)) {
      event.preventDefault();
      event.stopPropagation();
    }
  }, true);
})();
"""


def _origin(url: QUrl) -> tuple[str, str, int]:
    scheme = url.scheme().lower()
    return scheme, url.host().lower(), url.port(443 if scheme == "https" else 80)


def isWebUrl(url: QUrl) -> bool:
    return url.isValid() and url.scheme().lower() in {"http", "https"} and bool(url.host()) and not url.userInfo()


class AppWebPage(QWebEnginePage):
    externalOpenFailed = pyqtSignal()

    def __init__(
        self,
        profile: QWebEngineProfile,
        app_url: QUrl,
        parent: QWidget,
        open_external: Callable[[QUrl], bool] | None = None,
    ) -> None:
        super().__init__(profile, parent)
        self._app_url = QUrl(app_url)
        self._open_external = open_external or QDesktopServices.openUrl
        self._dialog_parent = parent
        self.newWindowRequested.connect(self.handleNewWindow)
        self.zoomFactorChanged.connect(self._restoreZoom)
        self.settings().setAttribute(QWebEngineSettings.WebAttribute.NavigateOnDropEnabled, False)
        script = QWebEngineScript()
        script.setName("sjtuclaw-main-guard")
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        script.setRunsOnSubFrames(False)
        script.setSourceCode(MAIN_PAGE_GUARD_SCRIPT)
        self.scripts().insert(script)
        self.setZoomFactor(1.0)
        profile.downloadRequested.connect(self.handleDownload)

    def _sameOrigin(self, url: QUrl) -> bool:
        return isWebUrl(url) and _origin(url) == _origin(self._app_url)

    def _appDocument(self, url: QUrl) -> bool:
        return self._sameOrigin(url) and url.path() in {"", "/"}

    def _fileResource(self, url: QUrl) -> bool:
        return self._sameOrigin(url) and re.fullmatch(r"/(?:attachments|downloads)/[^/]+", url.path()) is not None

    def _downloadLink(self, url: QUrl) -> bool:
        return self._fileResource(url) and QUrlQuery(url).queryItemValue("inline").lower() != "true"

    def _openLink(self, url: QUrl) -> None:
        if self._downloadLink(url):
            self.download(url)
        elif isWebUrl(url):
            try:
                opened = self._open_external(url)
            except Exception:
                opened = False
            if not opened:
                self.externalOpenFailed.emit()

    def acceptNavigationRequest(
        self, url: QUrl, navigation_type: QWebEnginePage.NavigationType, is_main_frame: bool,
    ) -> bool:
        if navigation_type == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            if not is_main_frame and self._sameOrigin(url):
                return True  # Internal PDF links retain their frame behavior.
            if url.hasFragment() and self._appDocument(url) and url.adjusted(QUrl.UrlFormattingOption.RemoveFragment) == self.url().adjusted(QUrl.UrlFormattingOption.RemoveFragment):
                return True
            self._openLink(url)
            return False
        if not is_main_frame:
            return True  # Native PDF preview and its internal frame navigations.
        # Scripts, redirects, history and reloads cannot replace the main app
        # with a third-party document or a same-origin API/resource response.
        return self._appDocument(url)

    def handleNewWindow(self, request: QWebEngineNewWindowRequest) -> None:
        if request.isUserInitiated():
            self._openLink(request.requestedUrl())
        # Never create another embedded page for links or script popups.

    def _restoreZoom(self, factor: float) -> None:
        if factor != 1.0:
            self.setZoomFactor(1.0)

    def handleDownload(self, request: QWebEngineDownloadRequest) -> None:
        if request.page() is not self:
            return  # The shared profile may also contain the SSO login page.
        if not self._fileResource(request.url()):
            request.cancel()
            return
        filename = Path(request.suggestedFileName()).name or "download"
        directory = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        target, _ = QFileDialog.getSaveFileName(
            self._dialog_parent, t("common.download", filename=filename), str(Path(directory)/filename),
        )
        if not target:
            request.cancel()
            return
        destination = Path(target)
        request.setDownloadDirectory(str(destination.parent))
        request.setDownloadFileName(destination.name)
        request.accept()
