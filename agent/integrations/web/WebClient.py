"""Small dependency-free client for public web search and page reading.

The client intentionally has no browser automation, login handling, form
submission, or private-network access.  It is a research capability for the
agent, not a way to act on third-party sites.
"""

from __future__ import annotations

from html import unescape
from ipaddress import ip_address
import re
import socket
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import httpx


class WebResearchError(Exception):
    pass


_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_RESULT_RE = re.compile(
    r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_SNIPPET_RE = re.compile(
    r'<(?:a|div)[^>]+class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</(?:a|div)>',
    re.IGNORECASE | re.DOTALL,
)


def _plain(html: str, limit: int = 2000) -> str:
    html = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", html, flags=re.I | re.S)
    text = _SPACE_RE.sub(" ", unescape(_TAG_RE.sub(" ", html))).strip()
    return text[:limit].rstrip()


def _safePublicUrl(value: str) -> str:
    parsed = urlparse(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise WebResearchError("Only public http(s) URLs can be read.")
    hostname = parsed.hostname
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(".local"):
        raise WebResearchError("Local network URLs cannot be read.")
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(hostname, None)}
    except OSError as exc:
        raise WebResearchError(f"Could not resolve host: {hostname}") from exc
    for address in addresses:
        ip = ip_address(address)
        if not ip.is_global:
            raise WebResearchError("Private, loopback, and link-local URLs cannot be read.")
    return value.strip()


class PublicWebClient:
    """Search DuckDuckGo's public HTML endpoint and read public HTML pages."""

    SEARCH_URL = "https://html.duckduckgo.com/html/"

    def __init__(self, timeout: float = 12.0, transport: httpx.BaseTransport | None = None) -> None:
        self._client = httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            headers={"User-Agent": "TJUclaw/0.1 public research"},
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def search(self, query: str, limit: int = 6) -> list[dict[str, str]]:
        clean = query.strip()
        if not clean:
            raise WebResearchError("query cannot be empty")
        safe_limit = max(1, min(int(limit), 10))
        try:
            response = self._client.get(self.SEARCH_URL, params={"q": clean})
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise WebResearchError(f"Web search failed: {exc}") from exc
        snippets = _SNIPPET_RE.findall(response.text)
        results: list[dict[str, str]] = []
        for index, match in enumerate(_RESULT_RE.findall(response.text)):
            href, title = match
            if href.startswith("//duckduckgo.com/l/"):
                # DuckDuckGo's HTML endpoint wraps ordinary result links in a
                # redirect. Extract its destination instead of sending the
                # agent a tracking URL.
                query_values = parse_qs(urlparse("https:" + href).query).get("uddg", [])
                href = unquote(query_values[0]) if query_values else ""
            if not href.startswith(("http://", "https://")):
                continue
            results.append({
                "title": _plain(title, 240),
                "url": href,
                "snippet": _plain(snippets[index], 420) if index < len(snippets) else "",
            })
            if len(results) >= safe_limit:
                break
        return results

    def readPage(self, url: str, max_chars: int = 12000) -> dict[str, str]:
        current = _safePublicUrl(url)
        for _ in range(4):
            try:
                response = self._client.get(current)
            except httpx.HTTPError as exc:
                raise WebResearchError(f"Web page request failed: {exc}") from exc
            if response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    raise WebResearchError("Web page returned a redirect without a location.")
                current = _safePublicUrl(urljoin(current, location))
                continue
            if response.status_code >= 400:
                raise WebResearchError(f"Web page returned HTTP {response.status_code}.")
            content_type = response.headers.get("content-type", "")
            if "html" not in content_type.lower() and content_type:
                raise WebResearchError("Only HTML pages can be read.")
            title_match = re.search(r"<title[^>]*>(.*?)</title>", response.text, flags=re.I | re.S)
            return {
                "url": current,
                "title": _plain(title_match.group(1), 300) if title_match else "",
                "text": _plain(response.text, max(1000, min(int(max_chars), 20000))),
            }
        raise WebResearchError("Too many redirects while reading the web page.")
