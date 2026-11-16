"""Strict robots decisions over a real local HTTP proxy, without external IO."""

from __future__ import annotations

import asyncio
import inspect
import ssl
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import pytest

from deploy.sidecars.crawl4ai_runtime.robots import StrictRobotsPolicy


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _policy(proxy_url, **kwargs):
    return StrictRobotsPolicy(proxy_url, **kwargs)


@asynccontextmanager
async def _proxy(responder):
    """A response fixture: never forwards or resolves the requested host."""
    seen = []
    active = set()

    async def handle(reader, writer):
        active.add(asyncio.current_task())
        try:
            raw = await reader.readuntil(b"\r\n\r\n")
            lines = raw.decode("latin-1").split("\r\n")
            target = lines[0].split()[1]
            headers = dict(line.lower().split(": ", 1) for line in lines[1:] if ": " in line)
            seen.append((target, headers))
            result = responder(target)
            if inspect.isawaitable(result):
                result = await result
            status, body, extra_headers = result
            if status == "disconnect":
                return
            if isinstance(body, str):
                body = body.encode()
            headers = {"Content-Type": "text/plain; charset=utf-8", **extra_headers}
            encoded = "".join(f"{key}: {value}\r\n" for key, value in headers.items()).encode()
            writer.write(
                f"HTTP/1.1 {status} Fixture\r\nContent-Length: {len(body)}\r\nConnection: close\r\n".encode()
                + encoded + b"\r\n" + body
            )
            await writer.drain()
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass
            active.discard(asyncio.current_task())

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}", seen
    finally:
        server.close()
        pending = list(active)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        await server.wait_closed()


@pytest.mark.anyio
async def test_same_origin_redirect_path_is_rechecked_against_cached_rules():
    async with _proxy(lambda _: (200, "User-agent: *\nDisallow: /private\n", {})) as (proxy, seen):
        policy = _policy(proxy)
        try:
            assert await policy.allowed("http://public.example/start") is True
            assert await policy.allowed("http://public.example/private/final") is False
            assert len(seen) == 1  # One request's rules, not one decision per host.
        finally:
            await policy.close()


@pytest.mark.anyio
async def test_cross_origin_target_uses_its_own_robots_rules():
    def respond(url):
        return 200, "User-agent: *\nDisallow: /" if urlsplit(url).hostname == "blocked.example" else "", {}

    async with _proxy(respond) as (proxy, seen):
        policy = _policy(proxy)
        try:
            assert await policy.allowed("http://public.example/start") is True
            assert await policy.allowed("http://blocked.example/final") is False
            assert [u for u, _ in seen] == ["http://public.example/robots.txt", "http://blocked.example/robots.txt"]
        finally:
            await policy.close()


@pytest.mark.anyio
@pytest.mark.parametrize("status,expected", [(200, True), (404, True), (410, True), (204, False), (401, False), (403, False), (429, False), (500, False), (503, False), ("disconnect", False)])
async def test_fetch_failures_never_become_robot_permission(status, expected):
    async with _proxy(lambda _: (status, "", {})) as (proxy, _):
        policy = _policy(proxy)
        try:
            assert await policy.allowed("http://public.example/page") is expected
        finally:
            await policy.close()


@pytest.mark.anyio
async def test_wildcards_longest_match_and_honest_agent_rules_are_respected():
    rules = """User-agent: *
Disallow: /

User-agent: XiaowaAssistant
Disallow: /files/*.pdf$
Disallow: /account/
Allow: /account/public/
"""
    async with _proxy(lambda _: (200, rules, {})) as (proxy, seen):
        policy = _policy(proxy)
        try:
            assert await policy.allowed("http://public.example/index") is True
            assert await policy.allowed("http://public.example/files/a.pdf") is False
            assert await policy.allowed("http://public.example/files/a.pdf.txt") is True
            assert await policy.allowed("http://public.example/account/private") is False
            assert await policy.allowed("http://public.example/account/public/help") is True
            assert await policy.allowed("http://public.example/index", "AnotherBot/1.0") is False
            assert seen[0][1]["user-agent"] == "xiaowaassistant/1.0"
        finally:
            await policy.close()


@pytest.mark.anyio
async def test_robot_redirects_are_manual_and_never_replay_server_cookies():
    def respond(url):
        if url.endswith("/robots.txt"):
            return 302, "", {"Location": "/actual-rules", "Set-Cookie": "untrusted=fixture; Path=/"}
        return 200, "User-agent: *\nDisallow: /blocked", {}

    async with _proxy(respond) as (proxy, seen):
        policy = _policy(proxy)
        try:
            assert await policy.allowed("http://public.example/blocked") is False
            assert [u for u, _ in seen] == ["http://public.example/robots.txt", "http://public.example/actual-rules"]
            assert all("cookie" not in h and "authorization" not in h for _, h in seen)
        finally:
            await policy.close()


@pytest.mark.anyio
@pytest.mark.parametrize("target", ["http://127.0.0.1/private", "http://169.254.169.254/latest", "file:///etc/passwd", "http://u:p@public.example/rules", "http://metadata.google.internal/"])
async def test_unsafe_robot_redirect_is_refused_before_second_request(target):
    async with _proxy(lambda _: (302, "", {"Location": target})) as (proxy, seen):
        policy = _policy(proxy)
        try:
            assert await policy.allowed("http://public.example/page") is False
            assert len(seen) == 1
        finally:
            await policy.close()


@pytest.mark.anyio
async def test_robot_redirect_limit_stops_before_sixth_follow():
    async with _proxy(lambda url: (302, "", {"Location": url + "x"})) as (proxy, seen):
        policy = _policy(proxy)
        try:
            assert await policy.allowed("http://public.example/page") is False
            assert len(seen) == 6  # Initial request plus five permitted redirects.
        finally:
            await policy.close()


@pytest.mark.anyio
@pytest.mark.parametrize("body,headers", [(b"x" * (512 * 1024 + 1), {}), (b"\xff\xfe", {}), ("<html>login</html>", {"Content-Type": "text/html"}), ("<html>login</html>", {})], ids=["oversized", "invalid-utf8", "html-mime", "html-body"])
async def test_large_invalid_or_html_robots_are_not_treated_as_empty_policy(body, headers):
    async with _proxy(lambda _: (200, body, headers)) as (proxy, _):
        policy = _policy(proxy)
        try:
            assert await policy.allowed("http://public.example/page") is False
        finally:
            await policy.close()


@pytest.mark.anyio
async def test_rules_do_not_survive_policy_close_or_cross_into_new_crawl():
    count = 0

    def respond(_):
        nonlocal count
        count += 1
        return 200, "" if count == 1 else "User-agent: *\nDisallow: /", {}

    async with _proxy(respond) as (proxy, seen):
        first = _policy(proxy)
        assert await first.allowed("http://public.example/page") is True
        await first.close()
        assert await first.allowed("http://public.example/page") is False
        second = _policy(proxy)
        try:
            assert await second.allowed("http://public.example/page") is False
            assert len(seen) == 2
        finally:
            await second.close()


@pytest.mark.parametrize("proxy", ["", "http://public.example:9000", "https://127.0.0.1:9000", "http://u:p@127.0.0.1:9000", "http://127.0.0.1:9000/path"])
def test_proxy_cannot_be_omitted_or_redirected_to_external_endpoint(proxy):
    with pytest.raises(ValueError):
        _policy(proxy)


@pytest.mark.anyio
async def test_robots_timeout_is_denied_inside_total_budget():
    async def never_respond(_):
        await asyncio.Event().wait()

    async with _proxy(never_respond) as (proxy, seen):
        policy = _policy(proxy)
        try:
            assert await asyncio.wait_for(policy.allowed("http://public.example/page"), timeout=3.0) is False
            assert len(seen) == 1
        finally:
            await policy.close()


@pytest.mark.anyio
async def test_untrusted_tls_certificate_cannot_become_robot_permission(tmp_path):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "public.example")])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("public.example")]), critical=False)
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = tmp_path / "fixture-cert.pem", tmp_path / "fixture-key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    key_path.chmod(0o600)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_path, key_path)
    attempts = []
    active = set()

    async def serve(reader, writer):
        active.add(asyncio.current_task())
        try:
            first = await reader.readuntil(b"\r\n\r\n")
            attempts.append(first.split(b"\r\n")[0])
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await writer.drain()
            await writer.start_tls(context)
            await reader.readuntil(b"\r\n\r\n")
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
        except (ssl.SSLError, ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (ssl.SSLError, ConnectionError):
                pass
            active.discard(asyncio.current_task())

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    policy = _policy(f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}")
    try:
        assert await policy.allowed("https://public.example/page") is False
        assert attempts == [b"CONNECT public.example:443 HTTP/1.1"]
    finally:
        await policy.close()
        server.close()
        pending = list(active)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        await server.wait_closed()
