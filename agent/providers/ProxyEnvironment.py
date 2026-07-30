"""Compatibility helpers for proxy environment variables used by HTTPX."""

from __future__ import annotations

import os
import warnings
from contextlib import contextmanager
from importlib.util import find_spec
from typing import Iterator


_PROXY_ENV_KEYS: tuple[str, ...] = (
    "ALL_PROXY",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "all_proxy",
    "https_proxy",
    "http_proxy",
)


@contextmanager
def compatibleProxyEnvironment() -> Iterator[None]:
    """Temporarily make common SOCKS proxy variables HTTPX-compatible.

    Some shells and proxy applications export ``socks://`` URLs. HTTPX accepts
    ``socks5://`` instead and requires the optional ``socksio`` dependency.
    Normalize the scheme when that dependency is present. Without it, hide
    only the unusable SOCKS variables while HTTP clients are constructed; this
    lets TUN/system routing continue to handle traffic and prevents startup
    from failing before the UI opens.
    """
    saved: dict[str, str] = {}
    socks_supported = find_spec("socksio") is not None
    ignored: list[str] = []

    for key in _PROXY_ENV_KEYS:
        value = os.environ.get(key)
        if value is None or not value.lower().startswith("socks://"):
            continue
        saved[key] = value
        if socks_supported:
            os.environ[key] = "socks5://" + value[len("socks://"):]
        else:
            os.environ.pop(key, None)
            ignored.append(key)

    if ignored:
        warnings.warn(
            "Ignoring unsupported socks:// proxy setting(s) "
            f"{', '.join(ignored)} while initializing HTTP clients. Install "
            "the project's SOCKS dependencies to use these proxy variables; "
            "TUN/system routing remains unaffected.",
            RuntimeWarning,
            stacklevel=2,
        )

    try:
        yield
    finally:
        for key in saved:
            os.environ.pop(key, None)
        os.environ.update(saved)
