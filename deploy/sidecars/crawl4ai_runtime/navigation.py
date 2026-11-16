"""Public-text navigation policy installed in a pinned Crawl4AI image.

CDP Fetch pauses each HTTP redirect before sending it, unlike page.route.
The existing upstream pinning proxy remains the only network transport.
"""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
from urllib.parse import urlsplit

APPLICATION_USER_AGENT = "XiaowaAssistant/1.0"
POLICY_REVISION = "xiaowa-public-text-v1"
REDIRECT_LIMIT: ContextVar[int] = ContextVar("xiaowa_redirect_limit", default=0)
STRICT_CSP = (
    "default-src 'none'; script-src 'none'; frame-src 'none'; child-src 'none'; "
    "worker-src 'none'; object-src 'none'; connect-src 'none'; img-src 'none'; "
    "media-src 'none'; font-src 'none'; style-src 'unsafe-inline'; form-action 'none'"
)


def parse_redirect_limit(value: str | None) -> int:
    if value is None:
        return 0
    if value not in {"0", "1", "2", "3", "4", "5"}:
        raise ValueError("invalid redirect limit")
    return int(value)


async def limit_context_middleware(request, call_next):
    from starlette.responses import JSONResponse

    try:
        limit = parse_redirect_limit(request.headers.get("x-xiaowa-max-redirects"))
    except ValueError:
        return JSONResponse({"detail": "invalid redirect limit"}, status_code=422)
    token = REDIRECT_LIMIT.set(limit)
    try:
        return await call_next(request)
    finally:
        REDIRECT_LIMIT.reset(token)


class NavigationGuard:
    def __init__(self, cdp, robots, *, main_frame: str, max_redirects: int):
        self.cdp, self.robots = cdp, robots
        self.main_frame = main_frame
        self.max_redirects = parse_redirect_limit(str(max_redirects))
        self.main_requests = 0
        self.pending_documents = 0
        self.final_status = None
        self.final_url = None
        self.final_headers = {}
        self.blocked = False
        self.closing = False
        self.tasks: set[asyncio.Task] = set()
        self.lock = asyncio.Lock()

    async def _fail(self, request_id: str, *, document: bool = True):
        if document:
            self.blocked = True
        try:
            await self.cdp.send("Fetch.failRequest", {"requestId": request_id, "errorReason": "BlockedByClient"})
        except Exception:
            self.blocked = True

    async def on_paused(self, event):
        async with self.lock:
            key = event.get("requestId", "")
            document = event.get("resourceType") == "Document"
            if self.closing or not document:
                await self._fail(key, document=False)
                return
            if event.get("frameId") != self.main_frame:
                await self._fail(key)
                return
            try:
                if "responseStatusCode" in event or "responseErrorReason" in event:
                    status = event.get("responseStatusCode", 0)
                    if not isinstance(status, int) or not (200 <= status < 300 or status in {301, 302, 303, 307, 308}):
                        await self._fail(key)
                        return
                    headers = [h for h in (event.get("responseHeaders") or []) if h.get("name", "").casefold() != "set-cookie"]
                    self.pending_documents -= 1
                    if self.pending_documents < 0:
                        await self._fail(key)
                        return
                    if 200 <= status < 300:
                        self.final_status = status
                        self.final_url = (event.get("request") or {}).get("url")
                        self.final_headers = {
                            h["name"].casefold(): h["value"] for h in headers
                            if not h["name"].casefold().startswith("x-xiaowa-")
                        }
                    if any(h.get("name", "").casefold() == "content-disposition" and "attachment" in h.get("value", "").casefold() for h in headers):
                        await self._fail(key)
                        return
                    # Multiple CSP headers intersect, preserving any stricter site policy.
                    headers.append({"name": "Content-Security-Policy", "value": STRICT_CSP})
                    response = {
                        "requestId": key, "responseCode": status,
                        "responseHeaders": headers,
                    }
                    if event.get("responseStatusText"):
                        response["responsePhrase"] = event["responseStatusText"]
                    await self.cdp.send("Fetch.continueResponse", response)
                    return
                request = event.get("request") or {}
                parsed = urlsplit(request.get("url", ""))
                if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password or request.get("method") != "GET":
                    await self._fail(key)
                    return
                self.main_requests += 1
                # Counts HTTP redirects and subsequent meta refresh navigations alike.
                if self.main_requests > self.max_redirects + 1 or not await self.robots.allowed(request["url"], APPLICATION_USER_AGENT):
                    await self._fail(key)
                    return
                headers = [
                    {"name": name, "value": str(value)}
                    for name, value in (request.get("headers") or {}).items()
                    if name.casefold() not in {"user-agent", "cookie", "authorization", "proxy-authorization"}
                    and not name.casefold().startswith("sec-ch-")
                ]
                headers.append({"name": "User-Agent", "value": APPLICATION_USER_AGENT})
                self.pending_documents += 1
                await self.cdp.send("Fetch.continueRequest", {"requestId": key, "headers": headers})
            except Exception:
                await self._fail(key)

    def dispatch(self, event):
        task = asyncio.create_task(self.on_paused(event))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def ensure_allowed(self):
        if self.blocked or not self.main_requests or self.pending_documents or self.final_status is None or not self.final_url:
            raise RuntimeError("public navigation policy rejected the crawl")

    async def close(self, page):
        self.closing = True
        try:
            # Close before detaching so queued meta refreshes cannot escape the guard.
            await page.close()
        finally:
            if self.tasks:
                await asyncio.gather(*tuple(self.tasks), return_exceptions=True)
            await self.robots.close()
            try:
                await self.cdp.detach()
            except Exception:
                pass


async def install_navigation_guard(page, context):
    from crawl4ai.egress_policy import proxy_url
    from .robots import StrictRobotsPolicy

    proxy = proxy_url()
    if not proxy:
        await page.close()
        raise RuntimeError("public navigation requires the upstream pinning proxy")
    robots = StrictRobotsPolicy(proxy, APPLICATION_USER_AGENT)
    try:
        cdp = await context.new_cdp_session(page)
        tree = await cdp.send("Page.getFrameTree")
        guard = NavigationGuard(cdp, robots, main_frame=tree["frameTree"]["frame"]["id"], max_redirects=REDIRECT_LIMIT.get())
        await cdp.send("Network.setBypassServiceWorker", {"bypass": True})
        await cdp.send("Network.setUserAgentOverride", {"userAgent": APPLICATION_USER_AGENT})
        cdp.on("Fetch.requestPaused", guard.dispatch)
        await cdp.send("Fetch.enable", {"patterns": [
            {"urlPattern": "*", "requestStage": "Request"},
            {"urlPattern": "*", "resourceType": "Document", "requestStage": "Response"},
        ]})
        return guard
    except Exception:
        await page.close()
        await robots.close()
        raise RuntimeError("public navigation policy could not be installed") from None
