"""Request-scoped robots checks through Crawl4AI's public-IP pinning proxy.

This module does not resolve or connect to target hosts itself. The supplied
loopback proxy must be the audited egress broker. Its DNS/IP checks apply to
every robots redirect as well as the browser's document requests. No browser,
school, or adapter credentials belong in this client.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
from urllib.parse import urljoin, urlsplit, urlunsplit

import aiohttp
from protego import Protego


_MAX_BYTES = 512 * 1024
_MAX_REDIRECTS = 5
_MAX_ORIGINS = 32
_NUMERIC_HOST = re.compile(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*", re.I)
_BLOCKED_HOSTS = {"localhost", "metadata", "metadata.google.internal", "kubernetes.default", "kubernetes.default.svc"}


def _public_origin(url: str) -> str:
    """Syntax/literal-IP guard; all DNS answers are checked by the proxy."""
    if not isinstance(url, str) or len(url) > 8192 or any(ord(c) < 32 for c in url):
        raise ValueError("invalid public URL")
    parsed = urlsplit(url)
    host = (parsed.hostname or "").casefold().rstrip(".")
    if parsed.scheme not in {"http", "https"} or not host or parsed.username or parsed.password:
        raise ValueError("invalid public URL")
    if parsed.fragment or parsed.port == 0 or "\\" in parsed.netloc or "%" in host:
        raise ValueError("invalid public URL")
    if host in _BLOCKED_HOSTS or host.endswith((".localhost", ".internal", ".local")):
        raise ValueError("non-public target")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if _NUMERIC_HOST.fullmatch(host) or ":" in host:
            raise ValueError("invalid IP notation") from None
        host.encode("idna")
    else:
        if not address.is_global:
            raise ValueError("non-public target")
    return urlunsplit((parsed.scheme, parsed.netloc.casefold(), "", "", ""))


class StrictRobotsPolicy:
    """One crawl owns one instance; each navigation path gets a fresh decision.

    A verified 404/410 means no robots file. All other non-200 statuses,
    network/TLS/parser failures, oversized bodies and excessive redirects deny
    access. Rules exist only in this instance's memory and are discarded on
    close. Call ``allowed`` before every main-document network request.
    """

    def __init__(self, proxy_url: str, user_agent: str = "XiaowaAssistant/1.0"):
        try:
            parsed = urlsplit(proxy_url)
            valid = (
                parsed.scheme == "http"
                and ipaddress.ip_address(parsed.hostname or "").is_loopback
                and parsed.port is not None and parsed.port > 0
                and not parsed.username and not parsed.password
                and parsed.path in {"", "/"} and not parsed.query and not parsed.fragment
            )
        except (ValueError, TypeError):
            valid = False
        if not valid:
            raise ValueError("a loopback egress pinning proxy is required")
        self._proxy_url = proxy_url
        self._user_agent = user_agent
        self._session: aiohttp.ClientSession | None = None
        self._rules: dict[str, Protego | bool] = {}
        self._lock = asyncio.Lock()
        self._closed = False

    async def allowed(self, url: str, user_agent: str | None = None) -> bool:
        if self._closed:
            return False
        try:
            origin = _public_origin(url)
            async with self._lock:
                if self._closed:
                    return False
                if origin not in self._rules:
                    if len(self._rules) >= _MAX_ORIGINS:
                        return False
                    self._rules[origin] = await self._fetch(origin + "/robots.txt")
                rules = self._rules[origin]
            if isinstance(rules, bool):
                return rules
            return rules.can_fetch(url, user_agent or self._user_agent) is True
        except Exception:
            # No exception text, target URL, headers or response body is logged.
            # CancelledError remains uncaught so a cancelled crawl stops IO.
            return False

    async def _fetch(self, url: str) -> Protego | bool:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                headers={"User-Agent": self._user_agent, "Accept": "text/plain"},
                timeout=aiohttp.ClientTimeout(total=2.0),
                cookie_jar=aiohttp.DummyCookieJar(),
                trust_env=False,
            )
        # One total deadline includes every robots redirect and body byte.
        async with asyncio.timeout(2.0):
            visited: set[str] = set()
            for hop in range(_MAX_REDIRECTS + 1):
                _public_origin(url)
                if url in visited:
                    return False
                visited.add(url)
                async with self._session.get(
                    url, proxy=self._proxy_url, allow_redirects=False, ssl=True,
                ) as response:
                    if response.status in {301, 302, 303, 307, 308}:
                        location = response.headers.get("Location", "")
                        if not location or hop == _MAX_REDIRECTS:
                            return False
                        url = urljoin(url, location)
                        continue
                    if response.status in {404, 410}:
                        return True
                    if response.status != 200:
                        return False
                    if response.content_type in {"text/html", "application/xhtml+xml"}:
                        return False
                    data = bytearray()
                    async for chunk in response.content.iter_chunked(16 * 1024):
                        data.extend(chunk)
                        if len(data) > _MAX_BYTES:
                            return False
                    text = bytes(data).decode("utf-8-sig", errors="strict")
                    if text.lstrip().startswith("<"):
                        return False
                    return Protego.parse(text)
        return False

    async def close(self) -> None:
        self._closed = True
        if self._session is not None:
            await self._session.close()
        self._rules.clear()
