"""Passive SJTU credential capture for the desktop embedded browser.

The desktop app's QWebEngineView IS the browser the user logs in with
(Settings->认证). This module listens passively - no bridge, no Playwright:

- **Cookie accumulation**: every ``cookieAdded`` for a recipe's capture
  domain is accumulated; when a site's session looks complete (all
  ``required_cookies`` present AND at least ``min_cookies`` total), the
  session is snapshotted to ``config/sjtu.json`` and, if the top-level page
  had navigated away (full-page login), the view navigates back to the app.

- **Completion URL**: the Settings page signals "done" by navigating to
  ``/?entry=webgui&auth=complete&site=<site>``; the URL-change handler then
  snapshots every cookie for that domain from the profile store (precise
  trigger for the iframe flow).

Only site data from ``CaptureRecipes`` is consulted; new sites are pure data.
"""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QUrl, QUrlQuery
from PyQt6.QtNetwork import QNetworkCookie
from PyQt6.QtWebEngineWidgets import QWebEngineView

try:  # Qt6 moved QWebEngineSettings into QtWebEngineCore
    from PyQt6.QtWebEngineCore import QWebEngineSettings
except ImportError:  # older PyQt6 exposed it on QtWebEngineWidgets
    from PyQt6.QtWebEngineWidgets import QWebEngineSettings  # type: ignore[no-redef]

from agent.integrations.sjtu.CaptureRecipes import CAPTURE_RECIPES, CaptureRecipe
from agent.integrations.sjtu.SjtuConfig import loadSjtuConfig, saveSjtuConfig

AUTH_COMPLETE_MARKER = "complete"


class SJTUAuthCapture:
    """Attaches cookie capture to a QWebEngineView (constructor installs handlers)."""

    def __init__(self, webview: QWebEngineView, app_url: QUrl) -> None:
        self._view = webview
        self._app_url = app_url
        #: Accumulated cookies per site (name -> value) from cookieAdded events.
        self._accumulated: dict[str, dict[str, str]] = {
            site: {} for site in CAPTURE_RECIPES
        }
        self._install()

    def _install(self) -> None:
        settings = self._view.settings()
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.ThirdPartyCookiesEnabled, True
        )
        self._store = self._view.page().profile().cookieStore()
        self._store.cookieAdded.connect(self._onCookieAdded)
        self._view.urlChanged.connect(self._onUrlChanged)

    # ── cookie accumulation (covers full-page login + auto-return) ──────

    def _onCookieAdded(self, cookie: QNetworkCookie) -> None:
        domain = (cookie.domain() or "").lower()
        for site, recipe in CAPTURE_RECIPES.items():
            if not domain.endswith(recipe.capture_domain_suffix):
                continue
            self._accumulated[site][cookie.name()] = _cookieValue(cookie)
            if self._sessionComplete(recipe, self._accumulated[site]):
                self._saveSession(site, dict(self._accumulated[site]))
                self._maybeReturnToApp(site)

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
        site = query.queryItemValue("site")
        recipe = CAPTURE_RECIPES.get(site)
        if recipe is None:
            return
        snapshot = self._snapshotFor(recipe)
        if snapshot:
            self._saveSession(site, snapshot)
            print(f"[webgui] SJTU 凭证已保存: {site} ({len(snapshot)} cookies)")

    # ── helpers ─────────────────────────────────────────────────────────

    def _snapshotFor(self, recipe: CaptureRecipe) -> dict[str, str]:
        snapshot: dict[str, str] = {}
        for cookie in self._store.allCookies():
            domain = (cookie.domain() or "").lower()
            if domain.endswith(recipe.capture_domain_suffix):
                snapshot[cookie.name()] = _cookieValue(cookie)
        return snapshot

    def _saveSession(self, site: str, cookies: dict[str, str]) -> None:
        if not cookies:
            return
        config = loadSjtuConfig()
        if site == "jwxt":
            config.jwxt.cookies = cookies
        elif site == "icourse":
            config.icourse.cookies = cookies
        else:
            return
        saveSjtuConfig(config)
        # Desktop mode shares the process with the runtime: hot-reload the
        # clients so the newly captured session is usable without a restart.
        try:
            from app.runtime import reloadSjtu
            reloadSjtu()
        except Exception:
            pass

    def _maybeReturnToApp(self, site: str) -> None:
        current = self._view.url()
        if current.host() == self._app_url.host():
            return
        print(f"[webgui] SJTU 登录捕获完成,返回应用: {site}")
        # Return with the completion marker so the app shows the toast and
        # reopens Settings on the Authentication tab - same UX as the
        # iframe "Finish & save" path.
        url = QUrl(self._app_url)
        query = QUrlQuery(url)
        query.addQueryItem("auth", AUTH_COMPLETE_MARKER)
        query.addQueryItem("site", site)
        url.setQuery(query)
        self._view.setUrl(url)


def _cookieValue(cookie: QNetworkCookie) -> str:
    value = cookie.value()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)
