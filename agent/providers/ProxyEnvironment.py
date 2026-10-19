"""Explicit HTTPX proxy configuration without mutating process environment."""
from __future__ import annotations

from importlib.util import find_spec
from typing import Any
import warnings

import httpx
from httpx._utils import URLPattern, get_environment_proxies


def proxyRoutes() -> dict[str, str | None]:
    routes = get_environment_proxies()
    socks_supported = find_spec("socksio") is not None
    for pattern, value in routes.items():
        if value and value.lower().startswith("socks://"):
            if socks_supported:
                routes[pattern] = "socks5://" + value[len("socks://"):]
            else:
                routes[pattern] = None
                warnings.warn("Ignoring unsupported socks:// proxy setting; install SOCKS support to use it.",
                              RuntimeWarning, stacklevel=2)
    return routes


def httpClientOptions(*, asynchronous: bool = False, transport: Any = None, library: Any = httpx) -> dict[str, Any]:
    if transport is not None:
        return {"trust_env": False}
    factory = library.AsyncHTTPTransport if asynchronous else library.HTTPTransport
    return {"trust_env": False, "mounts": {
        pattern: factory(proxy=value) if value is not None else None
        for pattern, value in proxyRoutes().items()
    }}


def httpRequestOptions(url: str) -> dict[str, Any]:
    target = httpx.URL(url)
    for pattern, proxy in sorted(((URLPattern(pattern), value) for pattern, value in proxyRoutes().items()),
                                 key=lambda item: item[0]):
        if pattern.matches(target):
            return {"trust_env": False, "proxy": proxy}
    return {"trust_env": False, "proxy": None}
