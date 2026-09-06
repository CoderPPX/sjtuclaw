"""my.sjtu.edu.cn (jAccount 门户 / 交我办) browser bridge - Phase 1 stub.

The portal exposes NO public API (Vue SPA; services are embedded subsystems),
so it can only be read through a live browser. Phase 1 ships a stub that
explains the requirement; the real desktop embedded-browser bridge (Phase 2)
will drive the webgui's QWebEngineView - see the implementation plan.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse


class MysjtuBridgeError(Exception):
    """Raised when my.sjtu browsing is requested without a browser bridge."""


#: Default JS used to extract the main content text of a portal page.
DEFAULT_EXTRACT_JS = "document.querySelector('main')?.innerText || document.body.innerText"

_MY_SJTU_SUFFIX_RE = re.compile(r"(^|\.)sjtu\.edu\.cn$", re.IGNORECASE)


class MysjtuBridge:
    """Seam for the desktop embedded-browser bridge (Phase 2).

    Phase 1: the runtime constructs this object when ``my_sjtu.enabled`` is
    set, but outside the desktop app no view is attached, so ``browse()``
    raises a clear ``MysjtuBridgeError`` instead of failing silently.
    """

    def __init__(self) -> None:
        # Phase 2: a process-wide singleton with an attached QWebEngineView.
        self._view = None

    def validateUrl(self, url: str) -> bool:
        """Allow-list check: host must be *.sjtu.edu.cn (anti-SSRF)."""
        try:
            host = (urlparse(url).hostname or "").lower()
        except ValueError:
            return False
        return bool(host) and bool(_MY_SJTU_SUFFIX_RE.search(host))

    async def browse(
        self,
        url: str,
        extract_js: str | None = None,
        timeout: float = 30.0,
    ) -> str:
        """Navigate the embedded browser to a portal page and return its text.

        Phase 1: raises ``MysjtuBridgeError`` - the portal requires the
        SJTUClaw desktop app's embedded browser, which is not available in
        this runtime.
        """
        if not self.validateUrl(url):
            raise MysjtuBridgeError(f"拒绝访问非 *.sjtu.edu.cn 的 URL: {url}")
        raise MysjtuBridgeError(
            "my.sjtu 门户无公开 API,浏览需要 SJTUClaw 桌面应用的嵌入浏览器(桥),"
            "该能力将在后续版本提供;当前运行时无法访问门户内容。"
        )
