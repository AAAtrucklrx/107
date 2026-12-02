"""Strict adapters for the loopback DeepSeek search / HTTP fetch sidecar."""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx

from xiaowo_web.evidence.clients import SidecarContractError
from xiaowo_web.evidence.models import CrawledPage, SearchBatch, SearchHit


MAX_BYTES = 5_000_000
MAX_RESPONSE_BYTES = 12_000_000


def _origin(url: str, *, for_fetch: bool = False) -> tuple[str, str, int]:
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError
        default_port = 443 if parsed.scheme == "https" else 80
        port = default_port if parsed.port is None else parsed.port
        if port not in {80, 443} or (for_fetch and port != default_port):
            raise ValueError
        host = parsed.hostname
        # Node serializes international names as ASCII and IPv6 in compressed form.
        if ":" in host:
            host = str(ipaddress.IPv6Address(host))
        elif not host.isascii():
            host = httpx.URL(url).raw_host.decode("ascii")
        return parsed.scheme, host.lower(), port
    except (ValueError, TypeError, httpx.InvalidURL) as exc:
        raise SidecarContractError("Node returned an invalid public URL") from exc


class _NodeClient:
    def __init__(self, base_url: str, *, timeout: float, client: httpx.AsyncClient | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._owned_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout), follow_redirects=False, trust_env=False,
            headers={"Accept": "application/json", "User-Agent": "xiaowa-evidence/1"},
        )

    async def _request(self, path: str, payload: dict | None = None) -> dict:
        # Only failure to connect gets one bounded retry. Once a request may
        # have reached the server, retrying could purchase another search turn.
        async with asyncio.timeout(self.timeout):
            for attempt in range(2):
                try:
                    async with self._client.stream(
                        "GET" if payload is None else "POST", f"{self.base_url}{path}",
                        json=payload, follow_redirects=False,
                    ) as response:
                        if response.status_code != 200:
                            raise SidecarContractError(f"Node sidecar returned HTTP {response.status_code}")
                        if "application/json" not in response.headers.get("content-type", "").casefold():
                            raise SidecarContractError("Node sidecar did not return JSON")
                        data = bytearray()
                        async for chunk in response.aiter_bytes():
                            data.extend(chunk)
                            if len(data) > MAX_RESPONSE_BYTES:
                                raise SidecarContractError("Node sidecar response exceeds the limit")
                        try:
                            parsed = json.loads(data)
                        except (ValueError, UnicodeError) as exc:
                            raise SidecarContractError("Node sidecar returned invalid JSON") from exc
                        if not isinstance(parsed, dict) or "error" in parsed:
                            raise SidecarContractError("Node sidecar returned an invalid result")
                        return parsed
                except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                    if attempt:
                        raise SidecarContractError("Node sidecar transport is unavailable") from exc
                except httpx.TransportError as exc:
                    raise SidecarContractError("Node sidecar transport did not complete") from exc
        raise SidecarContractError("Node sidecar request did not complete")

    async def close(self) -> None:
        if self._owned_client:
            await self._client.aclose()


class NodeSearchClient(_NodeClient):
    def __init__(self, base_url: str, *, timeout: float = 45.0, client: httpx.AsyncClient | None = None) -> None:
        super().__init__(base_url, timeout=timeout, client=client)

    async def health(self) -> bool:
        try:
            data = await self._request("/health")
            search = data.get("search")
            return isinstance(search, dict) and search.get("ready") is True and search.get("provider") == "deepseek"
        except (SidecarContractError, TimeoutError, httpx.HTTPError):
            return False

    async def search(self, query: str, *, limit: int = 10) -> SearchBatch:
        limit = max(1, min(limit, 20))
        data = await self._request("/v1/search", {"query": query, "maxResults": limit})
        results = data.get("results")
        if data.get("provider") != "deepseek" or not isinstance(results, list) or type(data.get("truncated")) is not bool:
            raise SidecarContractError("Node search contract is invalid")
        hits = []
        for item in results[:limit]:
            if not isinstance(item, dict) or any(not isinstance(item.get(key), str) for key in ("title", "url", "snippet")):
                raise SidecarContractError("Node search hit is invalid")
            _origin(item["url"])
            if len(item["url"]) > 4096 or len(item["title"]) > 2000 or len(item["snippet"]) > 20000:
                raise SidecarContractError("Node search hit exceeds the limit")
            published = item.get("publishedAt")
            if published is not None and not isinstance(published, str):
                raise SidecarContractError("Node search date is invalid")
            hits.append(SearchHit(title=item["title"].strip(), url=item["url"], snippet=item["snippet"],
                                  engine="deepseek", published_at=published))
        return SearchBatch(hits, partial=data["truncated"] or len(results) > limit)


class NodeFetchClient(_NodeClient):
    def __init__(self, base_url: str, *, timeout: float = 20.0, client: httpx.AsyncClient | None = None) -> None:
        super().__init__(base_url, timeout=timeout, client=client)

    async def health(self) -> bool:
        try:
            data = await self._request("/health")
            fetch = data.get("fetch")
            return bool(isinstance(fetch, dict) and fetch.get("ready") is True
                        and fetch.get("egress_protection") is True and fetch.get("robots") is True
                        and fetch.get("allow_internal_urls") is False and fetch.get("peer_ip_verification") is True)
        except (SidecarContractError, TimeoutError, httpx.HTTPError):
            return False

    async def crawl(self, url: str) -> CrawledPage:
        if not await self.health():
            raise SidecarContractError("Node fetch security health contract is not satisfied")
        data = await self._request("/v1/fetch", {"url": url, "maxBytes": MAX_BYTES, "timeoutMs": int(self.timeout * 1000)})
        markdown = data.get("markdown")
        content_type = data.get("contentType")
        status = data.get("status")
        size = data.get("bytes")
        if data.get("url") != url or not isinstance(data.get("finalUrl"), str):
            raise SidecarContractError("Node fetch response URL is invalid")
        src = _origin(url, for_fetch=True)
        dst = _origin(data["finalUrl"], for_fetch=True)
        host = src[1]
        https_upgrade = src == ("http", host, 80) and dst == ("https", host, 443)
        if dst != src and not https_upgrade:
            raise SidecarContractError("Node fetch response changed origin")
        if (type(status) is not int or not 200 <= status < 300
                or not isinstance(markdown, str) or not markdown.strip()
                or not isinstance(content_type, str) or content_type.split(";", 1)[0].strip().casefold() not in {"text/html", "text/plain"}
                or type(size) is not int or not 0 <= size <= MAX_BYTES
                or len(markdown.encode("utf-8")) > MAX_BYTES):
            raise SidecarContractError("Node fetch returned an unusable page")
        if (data.get("untrusted") is not True or type(data.get("truncated")) is not bool
                or data.get("robots_allowed") is not True or data.get("peer_ip_verified") is not True):
            raise SidecarContractError("Node fetch lacks complete public-page safety proof")
        title = data.get("title", "")
        if not isinstance(title, str):
            raise SidecarContractError("Node fetch title is invalid")
        return CrawledPage(
            requested_url=url, final_url=data["finalUrl"], title=title[:2000], markdown=markdown,
            status_code=status, content_type=content_type, fetched_at=datetime.now(UTC).isoformat(),
            published_at=None, content_hash=hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
            robots_allowed=True, peer_ip_verified=True, truncated=data["truncated"],
        )
