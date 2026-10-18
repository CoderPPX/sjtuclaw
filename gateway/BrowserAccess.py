"""Same-origin browser access without restricting external login navigation."""
from __future__ import annotations

import os
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Scope, Receive, Send


def _origin(value: str) -> tuple[str, str, int] | None:
    try:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None or url.password is not None:
            return None
        if url.path not in {"", "/"} or url.query or url.fragment:
            return None
        return url.scheme, url.hostname.lower(), url.port or (443 if url.scheme == "https" else 80)
    except ValueError:
        return None


class BrowserAccessMiddleware:
    """Validate Host and reject browser requests originating from other sites.

    Host allow-list additions are explicit deployment configuration. Requests
    without browser provenance remain usable by local native HTTP clients;
    this is not a substitute for authentication on a public deployment.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.allowed_hosts = {"localhost", "127.0.0.1", "::1"}
        for hostname in os.environ.get("SJTUCLAW_ALLOWED_HOSTS", "").split(","):
            hostname = hostname.strip().lower()
            if not hostname:
                continue
            parsed = _origin("http://" + (f"[{hostname}]" if hostname == "::1" else hostname))
            if parsed is None or parsed[1] != hostname or "*" in hostname:
                raise ValueError("SJTUCLAW_ALLOWED_HOSTS must contain exact hostnames without ports")
            self.allowed_hosts.add(hostname)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        hosts = headers.getlist("host")
        own_origin = _origin(f"{scope['scheme']}://{hosts[0]}") if len(hosts) == 1 else None
        if own_origin is None or own_origin[1] not in self.allowed_hosts:
            await JSONResponse({"detail": "Untrusted Host", "code":"errors.untrustedHost", "params":{}}, status_code=400)(scope, receive, send)
            return
        origins = headers.getlist("origin")
        # Reject cross-origin GETs too: some existing GET endpoints perform
        # credential probes. A top-level return from SSO is still permitted.
        cross_origin = bool(origins) and (len(origins) != 1 or _origin(origins[0]) != own_origin)
        fetch_site = headers.get("sec-fetch-site", "")
        cross_site = fetch_site in {"cross-site", "same-site"}
        navigation = scope["method"] in {"GET", "HEAD"} and headers.get("sec-fetch-mode") == "navigate"
        unsafe = scope["method"] not in {"GET", "HEAD", "OPTIONS"}
        referer = headers.get("referer")
        if unsafe and not origins and referer:
            try:
                parsed = urlsplit(referer)
                cross_origin |= _origin(f"{parsed.scheme}://{parsed.netloc}") != own_origin
            except ValueError:
                cross_origin = True
        if cross_origin or cross_site and not navigation:
            await JSONResponse({"detail": "Cross-origin requests are not allowed", "code":"errors.crossOrigin", "params":{}}, status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)
