"""Passive SJTU credential capture for the desktop embedded browser.

The desktop app's QWebEngineView IS the browser the user logs in with
(Settings->认证). This module listens passively - no bridge, no Playwright:

- **Cookie accumulation**: every ``cookieAdded`` for a recipe's capture
  domain is accumulated; when a site's session looks complete (all
  ``required_cookies`` present AND at least ``min_cookies`` total), the
  candidate session is validated by the recipe's probe and snapshotted to
  ``config/sjtu.json``. Only a validated session auto-returns the view to
  the app (full-page login), so a pre-auth cookie pair never bounces the
  user out of the login flow.

- **Completion URL**: the Settings page signals "done" by navigating to
  ``/?entry=webgui&auth=complete&site=<site>``; the URL-change handler then
  saves the accumulated cookies (precise trigger for the iframe flow).

Cookie names/values are str-decoded at the signal boundary - Qt delivers
``QByteArray`` and raw keys leak into config/probes otherwise.

Only site data from ``CaptureRecipes`` is consulted; new sites are pure data.
"""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QObject, Qt, QUrl, QUrlQuery, pyqtSignal, pyqtSlot
from PyQt6.QtNetwork import QNetworkCookie
from PyQt6.QtWebEngineWidgets import QWebEngineView

from agent.integrations.sjtu.CaptureRecipes import CAPTURE_RECIPES, CaptureRecipe
from agent.integrations.sjtu.SjtuConfig import SjtuConfig, loadSjtuConfig, updateSjtuConfig

AUTH_COMPLETE_MARKER = "complete"


def _log(message: str) -> None:
    # stderr: line-buffered even under nohup redirection, unlike stdout.
    print(f"[webgui] {message}", file=sys.stderr)


class _ValidationRelay(QObject):
    completed = pyqtSignal(str, int, object, bool)

    def __init__(self, callback: Callable[..., None], parent: QObject) -> None:
        super().__init__(parent)
        self._callback = callback
        self.completed.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    @pyqtSlot(str, int, object, bool)
    def _deliver(self, site: str, generation: int, cookies: object, valid: bool) -> None:
        self._callback(site, generation, cookies, valid)


class SJTUAuthCapture:
    """Attaches cookie capture to a QWebEngineView (constructor installs handlers)."""

    def __init__(self, webview: QWebEngineView, app_url: QUrl) -> None:
        self._view = webview
        self._app_url = app_url
        #: Accumulated cookies per site (name -> value) from cookieAdded events.
        self._accumulated: dict[str, dict[str, str]] = {
            site: {} for site in CAPTURE_RECIPES
        }
        #: Optional callback(site) invoked on the Qt main thread after a
        #: session is validated and saved (desktop shell closes the login
        #: window / refreshes the app page on it).
        self.onSaved: Callable[[str], None] | None = None
        self.onChecked: Callable[[str, bool], None] | None = None
        self._active_site: str | None = None
        self._generations = {site: 0 for site in CAPTURE_RECIPES}
        self._validating: set[str] = set()
        self._pending: set[str] = set()
        self._manual: set[str] = set()
        self._relay = _ValidationRelay(self._validationFinished, webview)
        self._install()

    def _install(self) -> None:
        self._store = self._view.page().profile().cookieStore()
        self._store.cookieAdded.connect(self._onCookieAdded)
        self._view.urlChanged.connect(self._onUrlChanged)
        # The cookie store only starts delivering cookieAdded after the
        # profile handled its first page load - a loadAllCookies() call made
        # any earlier is silently dropped. Replay once to re-capture a
        # session force-persisted from a previous run.
        self._view.loadFinished.connect(self._onFirstLoadFinished)

    def _onFirstLoadFinished(self, ok: bool) -> None:
        _log(f"first load finished: ok={ok}")
        if not ok:
            return
        try:
            self._view.loadFinished.disconnect(self._onFirstLoadFinished)
        except TypeError:
            pass
        # Self-heal: cookies force-persisted from a previous run (a live
        # login session) seed the accumulation and re-capture without any
        # user action. loadAllCookies() cannot do this in Qt 6.4 - it never
        # surfaces cookies that were not re-issued during this run - so the
        # seed reads the profile's Chromium cookie database directly.
        self._seedFromProfileStore()
        for site in CAPTURE_RECIPES:
            cookies = dict(self._accumulated[site])
            if cookies and self._sessionComplete(CAPTURE_RECIPES[site], cookies):
                # Silent: a boot re-capture is maintenance, not a login event -
                # never pop toasts / reopen Settings / close windows on it.
                self._queueValidation(site)

    def _seedFromProfileStore(self) -> None:
        """Merge persisted cookies from the profile's Chromium cookie DB.

        ``QWebEngineCookieStore.loadAllCookies()`` is a no-op in Qt 6.4 for
        cookies that were never re-issued in this run (persisted cookies are
        materialized lazily, per domain, on first use), so the accumulated
        view is seeded from disk instead. Only plaintext values are usable;
        entries encrypted by other platform backends are skipped.
        """
        import os
        import shutil
        import sqlite3
        import tempfile
        from PyQt6.QtCore import QStandardPaths
        profile = self._view.page().profile()
        base = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation)
        db_path = os.path.join(base, "QtWebEngine", profile.storageName(), "Cookies")
        if not os.path.exists(db_path):
            _log(f"profile cookie db not found: {db_path}")
            return
        fd, tmp_path = tempfile.mkstemp(suffix=".sqlite")
        os.close(fd)
        try:
            shutil.copy2(db_path, tmp_path)  # Chromium holds the original locked
            conn = sqlite3.connect(f"file:{tmp_path}?mode=ro", uri=True)
            rows = conn.execute(
                "SELECT host_key, name, value, encrypted_value FROM cookies"
            ).fetchall()
            conn.close()
        finally:
            os.unlink(tmp_path)
        for host_key, name, value, _encrypted in rows:
            host = (host_key or "").lower()
            for site, recipe in CAPTURE_RECIPES.items():
                if host.endswith(recipe.capture_domain_suffix) and value:
                    self._accumulated[site][name] = value

    # ── cookie accumulation (covers full-page login + auto-return) ──────

    def _onCookieAdded(self, cookie: QNetworkCookie) -> None:
        domain = (cookie.domain() or "").lower()
        for site, recipe in CAPTURE_RECIPES.items():
            if not domain.endswith(recipe.capture_domain_suffix):
                continue
            name = _cookieName(cookie)
            _log(f"SJTU cookie: {site} {name}")
            self._accumulated[site][name] = _cookieValue(cookie)
            if self._sessionComplete(recipe, self._accumulated[site]):
                self._queueValidation(site)

    def _sessionComplete(self, recipe: CaptureRecipe, cookies: dict[str, str]) -> bool:
        if len(cookies) < recipe.min_cookies:
            return False
        return all(name in cookies for name in recipe.required_cookies)

    # ── completion URL (precise trigger for the iframe flow) ────────────

    def _onUrlChanged(self, url: QUrl) -> None:
        if url.host() != self._app_url.host():
            return
        query = QUrlQuery(url)
        if query.queryItemValue("auth") != AUTH_COMPLETE_MARKER:
            return
        site = query.queryItemValue("site") or "auto"
        if site == "auto":
            targets = list(CAPTURE_RECIPES)
        elif site in CAPTURE_RECIPES:
            targets = [site]
        else:
            return
        # Session cookies that were used but not re-issued (no Set-Cookie ->
        # no cookieAdded event) never reach the accumulation on their own;
        # seed from the profile's cookie database before snapshotting.
        pending = [
            s for s in targets
            if not self._sessionComplete(CAPTURE_RECIPES[s], self._accumulated[s])
        ]
        if pending:
            self._seedFromProfileStore()
        for target in targets:
            snapshot = dict(self._accumulated[target])
            if not snapshot:
                _log(f"SJTU 未捕获到 {target} 的任何 cookie;请先在本窗口内访问该站点")
                continue
            self._queueValidation(target)

    # ── helpers ─────────────────────────────────────────────────────────

    def beginLogin(self, site: str) -> None:
        self._generations[site] += 1
        self._active_site = site

    def cancelLogin(self, site: str) -> None:
        self._generations[site] += 1
        self._manual.discard(site)
        self._pending.discard(site)
        if self._active_site == site:
            self._active_site = None

    def checkSession(self, site: str, manual: bool = False) -> None:
        if site != self._active_site:
            return
        if manual:
            self._manual.add(site)
        recipe = CAPTURE_RECIPES[site]
        if not self._sessionComplete(recipe, self._accumulated[site]):
            try:
                self._seedFromProfileStore()
            except Exception:
                _log(f"SJTU 无法读取登录窗口凭据: {site}")
        if not self._sessionComplete(recipe, self._accumulated[site]):
            self._manual.discard(site)
            if manual and self.onChecked is not None:
                self.onChecked(site, False)
            return
        self._queueValidation(site)

    def _queueValidation(self, site: str) -> None:
        if site in self._validating:
            self._pending.add(site)
            return
        snapshot = dict(self._accumulated[site])
        if not snapshot:
            return
        self._validating.add(site)
        generation = self._generations[site]
        recipe = CAPTURE_RECIPES[site]
        relay = self._relay

        def validate() -> None:
            try:
                valid = recipe.probe is None or recipe.probe(snapshot)
            except Exception:
                valid = False
            try:
                relay.completed.emit(site, generation, snapshot, valid)
            except RuntimeError:
                pass  # The desktop may have closed during the request.

        threading.Thread(target=validate, name=f"sjtu-check-{site}", daemon=True).start()

    def _validationFinished(self, site: str, generation: int, cookies: dict[str, str], valid: bool) -> None:
        self._validating.discard(site)
        pending = site in self._pending
        self._pending.discard(site)
        if generation != self._generations[site] or cookies != self._accumulated[site]:
            if pending:
                self._queueValidation(site)
            return
        try:
            saved = valid and self._saveSession(site, cookies, notify=False, validated=True)
        except Exception:
            saved = False
            _log(f"SJTU 凭证保存失败: {site}")
        manual = site in self._manual
        self._manual.discard(site)
        if manual and self.onChecked is not None:
            self.onChecked(site, saved)
        if saved:
            # An explicit login completes even when its validated credentials
            # equal the saved snapshot. Background maintenance stays silent.
            if self._active_site == site and self.onSaved is not None:
                self.onSaved(site)
            self._maybeReturnToApp(site)

    def _saveSession(self, site: str, cookies: dict[str, str], *, notify: bool = True, validated: bool = False) -> bool:
        """Validate (probe) and persist; return True when the session is saved.

        ``notify=False`` marks maintenance saves (boot self-heal): they must
        not fire ``onSaved`` (no window close / page refresh / toast). An
        unchanged snapshot is an idempotent no-op for both.
        """
        if not cookies:
            return False
        recipe = CAPTURE_RECIPES.get(site)
        if not validated and recipe is not None and recipe.probe is not None and not recipe.probe(cookies):
            # Pre-auth cookie pairs look identical to a logged-in session;
            # the probe asks the server. Stay silent in the UI, keep listening.
            _log(f"SJTU 捕获校验未通过(尚未登录?): {site} - 继续监听")
            return False
        config = loadSjtuConfig()
        if site == "jwxt":
            current: dict[str, str] = config.jwxt.cookies
        elif site == "icourse":
            current = config.icourse.cookies
        else:
            return False
        if current == cookies:
            return True  # already saved verbatim - nothing to notify about
        def applyCookies(latest: SjtuConfig) -> None:
            credential = latest.jwxt if site == "jwxt" else latest.icourse
            credential.cookies = dict(cookies)
        updateSjtuConfig(applyCookies)
        # Desktop mode shares the process with the runtime: hot-reload the
        # clients so the newly captured session is usable without a restart.
        try:
            from app.runtime import reloadSjtu
            reloadSjtu()
        except Exception:
            pass
        if notify and self.onSaved is not None:
            try:
                self.onSaved(site)
            except Exception:
                _log(f"onSaved callback failed: {site}")
        return True

    def _maybeReturnToApp(self, site: str) -> None:
        current = self._view.url()
        if current.host() == self._app_url.host():
            return
        _log(f"SJTU 登录捕获完成,返回应用: {site}")
        # Return with the completion marker so the app shows the toast and
        # reopens Settings on the Authentication tab - same UX as the
        # iframe "Finish & save" path.
        url = QUrl(self._app_url)
        query = QUrlQuery(url)
        query.addQueryItem("auth", AUTH_COMPLETE_MARKER)
        query.addQueryItem("site", site)
        url.setQuery(query)
        self._view.setUrl(url)


def _cookieName(cookie: QNetworkCookie) -> str:
    return bytes(cookie.name()).decode("utf-8", errors="replace")


def _cookieValue(cookie: QNetworkCookie) -> str:
    return bytes(cookie.value()).decode("utf-8", errors="replace")
