"""Manual probe inside the hardened crawler image; no public network traffic.

Run with ``docker exec -i <crawler-container> python - < this-file``. This is
deliberately outside pytest collection: it requires the actual sandboxed
Chromium runtime. The fixture proxy never resolves or forwards target URLs.
Only fixed case names, status and assertion counts are printed.
"""

from __future__ import annotations

import asyncio
import json
from urllib.parse import urlsplit

from playwright.async_api import Error, async_playwright

from xiaowa_crawl_policy.navigation import APPLICATION_USER_AGENT, NavigationGuard
from xiaowa_crawl_policy.robots import StrictRobotsPolicy


class Probe:
    def __init__(self):
        self.assertions = 0
        self.phase = "startup"
        self.seen = []
        self.active = set()

    def check(self, condition):
        self.assertions += 1
        if not condition:
            raise AssertionError("navigation policy assertion failed")

    def fixture(self, host, path):
        if host not in {"fixture.example", "unavailable.example"}:
            return 403, {}, b""
        if path == "/robots.txt":
            if host == "unavailable.example":
                return 503, {}, b""
            return 200, {"Content-Type": "text/plain"}, b"User-agent: *\nDisallow: /denied\n"
        redirects = {"/start": "/final", "/double": "/middle", "/middle": "/final-2", "/to-denied": "/denied"}
        if path in redirects:
            return 302, {"Location": redirects[path]}, b""
        headers = {"Content-Type": "text/html; charset=utf-8"}
        if path == "/credentialed":
            headers["Set-Cookie"] = "response_fixture=1; Path=/"
        if path == "/content":
            body = b"""<!doctype html><title>Fixture</title><main>Public text</main>
<script>fetch('/inline-script-ran')</script><script src='/script.js'></script>
<iframe src='/frame'></iframe><img src='/image.png'>
<style>@import url('/stylesheet.css');</style>"""
        else:
            body = b"<!doctype html><title>Fixture</title><main>Public text</main>"
        return 200, headers, body

    async def handle_proxy(self, reader, writer):
        self.active.add(asyncio.current_task())
        try:
            raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5)
            lines = raw.decode("latin-1").split("\r\n")
            method, target, _ = lines[0].split(" ", 2)
            parsed = urlsplit(target)
            host, path = parsed.hostname, parsed.path or "/"
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    key, value = line.split(":", 1)
                    headers[key.casefold()] = value.strip()
            self.seen.append((method, host, path, headers))
            if method != "GET" or parsed.scheme != "http":
                status, extra, body = 403, {}, b""
            else:
                status, extra, body = self.fixture(host, path)
            wire_headers = "".join(f"{key}: {value}\r\n" for key, value in extra.items()).encode()
            writer.write(
                f"HTTP/1.1 {status} Fixture\r\nContent-Length: {len(body)}\r\nConnection: close\r\n".encode()
                + wire_headers + b"\r\n" + body
            )
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError, asyncio.TimeoutError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
            self.active.discard(asyncio.current_task())

    async def case(self, browser, proxy, *, name, path, limit, success, expected_paths, final_path=None, credentials=False, host="fixture.example"):
        self.phase = name
        start = len(self.seen)
        context = await browser.new_context(
            user_agent=APPLICATION_USER_AGENT,
            java_script_enabled=False,
            service_workers="block",
            ignore_https_errors=False,
            accept_downloads=False,
            extra_http_headers={"Authorization": "Bearer synthetic-fixture", "sec-ch-ua": "synthetic-fixture"} if credentials else {},
        )
        page = await context.new_page()
        robots = StrictRobotsPolicy(proxy, APPLICATION_USER_AGENT)
        guard = None
        try:
            if credentials:
                await context.add_cookies([{"name": "input_fixture", "value": "1", "url": "http://fixture.example/"}])
            cdp = await context.new_cdp_session(page)
            tree = await cdp.send("Page.getFrameTree")
            guard = NavigationGuard(cdp, robots, main_frame=tree["frameTree"]["frame"]["id"], max_redirects=limit)
            await cdp.send("Network.setBypassServiceWorker", {"bypass": True})
            await cdp.send("Network.setUserAgentOverride", {"userAgent": APPLICATION_USER_AGENT})
            cdp.on("Fetch.requestPaused", guard.dispatch)
            await cdp.send("Fetch.enable", {"patterns": [
                {"urlPattern": "*", "requestStage": "Request"},
                {"urlPattern": "*", "resourceType": "Document", "requestStage": "Response"},
            ]})
            navigation_failed = False
            try:
                await page.goto(f"http://{host}{path}", wait_until="load", timeout=8_000)
            except Error:
                navigation_failed = True
            if success:
                self.check(not navigation_failed)
                guard.ensure_allowed()
                self.check(guard.final_status == 200)
                self.check(guard.final_url == f"http://{host}{final_path or path}")
                self.check(await page.title() == "Fixture")
            else:
                self.check(guard.blocked)
                try:
                    guard.ensure_allowed()
                except RuntimeError:
                    pass
                else:
                    self.check(False)
            if credentials:
                self.check(not any(cookie["name"] == "response_fixture" for cookie in await context.cookies()))
        finally:
            if guard is not None:
                await guard.close(page)
            else:
                await page.close()
                await robots.close()
            await context.close()
        requests = [row for row in self.seen[start:] if row[1] in {"fixture.example", "unavailable.example"}]
        documents = [row[2] for row in requests if row[2] != "/robots.txt"]
        self.check(documents == expected_paths)
        self.check(sum(row[2] == "/robots.txt" for row in requests) == 1)
        self.check(all(row[0] == "GET" for row in requests))
        self.check(all(row[3].get("user-agent") == APPLICATION_USER_AGENT for row in requests))
        self.check(all("authorization" not in row[3] and "cookie" not in row[3] and "proxy-authorization" not in row[3] for row in requests))
        self.check(all(not any(key.startswith("sec-ch-") for key in row[3]) for row in requests))
        print(json.dumps({"case": name, "status": "passed", "assertions": self.assertions}), flush=True)

    async def run(self):
        server = await asyncio.start_server(self.handle_proxy, "127.0.0.1", 0)
        proxy = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        try:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(
                    headless=True, chromium_sandbox=True, proxy={"server": proxy},
                    args=["--disable-dev-shm-usage"],
                )
                try:
                    await self.case(browser, proxy, name="redirect-allowed", path="/start", limit=1, success=True, expected_paths=["/start", "/final"], final_path="/final")
                    await self.case(browser, proxy, name="redirect-zero-budget", path="/start", limit=0, success=False, expected_paths=["/start"])
                    await self.case(browser, proxy, name="redirect-one-budget", path="/double", limit=1, success=False, expected_paths=["/double", "/middle"])
                    await self.case(browser, proxy, name="robots-denied-seed", path="/denied", limit=1, success=False, expected_paths=[])
                    await self.case(browser, proxy, name="robots-denied-final", path="/to-denied", limit=1, success=False, expected_paths=["/to-denied"])
                    await self.case(browser, proxy, name="robots-unavailable", path="/page", limit=1, success=False, expected_paths=[], host="unavailable.example")
                    await self.case(browser, proxy, name="resources-blocked", path="/content", limit=0, success=True, expected_paths=["/content"])
                    await self.case(browser, proxy, name="credentials-removed", path="/credentialed", limit=0, success=True, expected_paths=["/credentialed"], credentials=True)
                finally:
                    await browser.close()
        finally:
            server.close()
            pending = list(self.active)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            await server.wait_closed()


async def main():
    probe = Probe()
    try:
        await asyncio.wait_for(probe.run(), timeout=90)
    except Exception as exc:
        print(json.dumps({"status": "failed", "case": probe.phase, "error_type": type(exc).__name__, "assertions": probe.assertions}), flush=True)
        return 1
    print(json.dumps({"status": "passed", "cases": 8, "assertions": probe.assertions}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
