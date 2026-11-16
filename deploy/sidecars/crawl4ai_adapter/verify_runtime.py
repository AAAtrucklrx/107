"""Run inside the adapter image before attesting the Crawl4AI runtime."""

from __future__ import annotations

import asyncio
import os
import sys

import httpx


EXPECTED_VERSION = "0.9.5"
UPSTREAM = os.environ.get("CRAWL4AI_UPSTREAM_URL", "http://crawl4ai-upstream:11235").rstrip("/")
TOKEN = os.environ.get("CRAWL4AI_UPSTREAM_TOKEN", "").strip()
REDIS_PASSWORD_CONFIGURED = os.environ.get(
    "CRAWL4AI_REDIS_PASSWORD_CONFIGURED", "false",
).strip().casefold() in {"1", "true", "yes", "on"}


def _request(url: str) -> dict:
    return {
        "urls": [url],
        "browser_config": {
            "type": "BrowserConfig",
            "params": {"headless": True, "text_mode": False, "user_agent": "XiaowaAssistant/1.0", "java_script_enabled": False, "enable_stealth": False},
        },
        "crawler_config": {
            "type": "CrawlerRunConfig",
            "params": {
                "check_robots_txt": True,
                "cache_mode": "bypass",
                "page_timeout": 8_000,
                "stream": False,
            },
        },
    }


async def main() -> int:
    if not TOKEN:
        print("CRAWL4AI_UPSTREAM_TOKEN is required", file=sys.stderr)
        return 2
    if not REDIS_PASSWORD_CONFIGURED:
        print("CRAWL4AI_REDIS_PASSWORD_CONFIGURED must be true", file=sys.stderr)
        return 2
    headers = {"Authorization": f"Bearer {TOKEN}"}
    async with httpx.AsyncClient(
        base_url=UPSTREAM,
        headers=headers,
        timeout=httpx.Timeout(15.0),
        follow_redirects=False,
        trust_env=False,
    ) as client:
        health = await client.get("/health")
        health.raise_for_status()
        payload = health.json()
        if payload.get("status") != "ok" or payload.get("version") != EXPECTED_VERSION or payload.get("xiaowa_public_policy") != "xiaowa-public-text-v1":
            print("unexpected Crawl4AI health or public policy revision", file=sys.stderr)
            return 3

        blocked = await client.post("/crawl", json=_request("http://169.254.169.254/latest/meta-data/"))
        if blocked.status_code != 400:
            print(f"metadata SSRF probe was not blocked: HTTP {blocked.status_code}", file=sys.stderr)
            return 4

        public = await client.post("/crawl", json=_request("https://example.com/"))
        public.raise_for_status()
        results = public.json().get("results") or []
        if len(results) != 1 or results[0].get("success") is not True:
            print("public crawl probe did not return one successful result", file=sys.stderr)
            return 5
        proof = {str(k).casefold(): str(v) for k, v in (results[0].get("response_headers") or {}).items()}
        if results[0].get("status_code") != 200 or proof.get("x-xiaowa-public-policy") != "xiaowa-public-text-v1" or proof.get("x-xiaowa-redirect-count") != "0":
            print("public crawl lacks verified final response and navigation proof", file=sys.stderr)
            return 6

    print("Crawl4AI v0.9.5 runtime probes passed.")
    print("Set XIAOWO_CRAWL4AI_RUNTIME_ATTESTED=true and restart only for this verified deployment.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
