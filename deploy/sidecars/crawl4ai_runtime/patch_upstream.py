"""Apply bounded, anchor-checked changes to the pinned official 0.9.5 image."""
from importlib.metadata import version
from pathlib import Path

if version("crawl4ai") != "0.9.5":
    raise RuntimeError("unexpected Crawl4AI version; re-audit before patching")

library = Path("/usr/local/lib/python3.12/site-packages/crawl4ai")


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise RuntimeError("upstream patch anchor changed; re-audit required")
    return source.replace(before, after, 1)


def save(path, source):
    compile(source, str(path), "exec")
    path.write_text(source)


path = library / "browser_manager.py"
source = path.read_text()
automation_flag = '            "--disable-blink-features=AutomationControlled",\n'
if source.count(automation_flag) != 2:
    raise RuntimeError("unexpected automation-flag count; re-audit required")
source = source.replace(automation_flag, "")
if "--disable-blink-features=AutomationControlled" in source:
    raise RuntimeError("automation evasion flag remains")
source = replace_once(source, '            "java_script_enabled": self.config.java_script_enabled,', '            "java_script_enabled": False,\n            "service_workers": "block",')
save(path, source)

path = library / "async_crawler_strategy.py"
source = path.read_text()
source = replace_once(source, 'from __future__ import annotations\n', 'from __future__ import annotations\n\nfrom xiaowa_crawl_policy.navigation import install_navigation_guard, POLICY_REVISION\n')
source = replace_once(source, '        # Get page for session\n        page, context = await self.browser_manager.get_page(crawlerRunConfig=config)\n', '        # Get page for session\n        page, context = await self.browser_manager.get_page(crawlerRunConfig=config)\n        xiaowa_guard = None\n')
source = replace_once(source, '        try:\n            # Push updated UA', '        try:\n            xiaowa_guard = await install_navigation_guard(page, context)\n            # Push updated UA')
source = replace_once(source, '            # Return complete response\n', '            xiaowa_guard.ensure_allowed()\n            status_code = xiaowa_guard.final_status\n            response_headers = dict(xiaowa_guard.final_headers)\n            redirected_url = xiaowa_guard.final_url\n            redirected_status_code = xiaowa_guard.final_status\n            response_headers["x-xiaowa-public-policy"] = POLICY_REVISION\n            response_headers["x-xiaowa-redirect-count"] = str(xiaowa_guard.main_requests - 1)\n\n            # Return complete response\n')
source = replace_once(source, '        finally:\n            # Always clean up event listeners', '        finally:\n            if xiaowa_guard is not None:\n                await xiaowa_guard.close(page)\n            # Always clean up event listeners')
save(path, source)

path = Path('/app/egress_proxy.py')
source = path.read_text()
source = replace_once(source, 'import os\n', 'import os\nfrom xiaowa_crawl_policy.peer import verify_peer, reject_upstream_proxy\nreject_upstream_proxy(os.environ)\n')
source = replace_once(source, '                asyncio.open_connection(*dst), timeout=30\n            )\n', '                asyncio.open_connection(*dst), timeout=30\n            )\n            verify_peer(up_writer, pin.ip)\n')
source = replace_once(source, '            return await asyncio.wait_for(\n                asyncio.open_connection(pin.ip, port), timeout=30\n            )\n', '            reader, writer = await asyncio.wait_for(\n                asyncio.open_connection(pin.ip, port), timeout=30\n            )\n            verify_peer(writer, pin.ip)\n            return reader, writer\n')
save(path, source)

path = Path("/app/server.py")
source = path.read_text()
source = replace_once(source, '@app.post("/crawl")\n', 'from xiaowa_crawl_policy.navigation import limit_context_middleware\napp.middleware("http")(limit_context_middleware)\n\n\n@app.post("/crawl")\n')
source = replace_once(source, 'return {"status": "ok", "timestamp": time.time(), "version": __version__}', 'return {"status": "ok", "timestamp": time.time(), "version": __version__, "xiaowa_public_policy": "xiaowa-public-text-v1"}')
save(path, source)
print("Pinned Crawl4AI 0.9.5 public-text policy installed")
