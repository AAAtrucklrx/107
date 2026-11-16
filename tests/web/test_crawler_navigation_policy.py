import pytest

from deploy.sidecars.crawl4ai_runtime.navigation import NavigationGuard, parse_redirect_limit


@pytest.fixture
def anyio_backend():
    return "asyncio"


class CDP:
    def __init__(self):
        self.calls = []

    async def send(self, name, params=None):
        self.calls.append((name, params or {}))
        return {}


class Robots:
    def __init__(self, allowed=True):
        self.result = allowed
        self.urls = []

    async def allowed(self, url, user_agent=None):
        self.urls.append(url)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def event(key='1', url='https://example.com/', **fields):
    return {'requestId': key, 'frameId': 'main', 'resourceType': 'Document',
            'request': {'url': url, 'method': 'GET', 'headers': {'Cookie': 'never-send', 'sec-ch-ua': 'spoof', 'Accept': 'text/html'}}, **fields}


def test_redirect_limit_is_bounded_and_default_closed():
    assert parse_redirect_limit(None) == 0
    assert parse_redirect_limit('5') == 5
    for value in ['6', '-1', 'true', '1.2']:
        with pytest.raises(ValueError):
            parse_redirect_limit(value)


@pytest.mark.anyio
async def test_each_navigation_checks_robots_and_enforces_limit_before_send():
    cdp, robots = CDP(), Robots()
    guard = NavigationGuard(cdp, robots, main_frame='main', max_redirects=1)
    await guard.on_paused(event())
    await guard.on_paused(event('2', 'https://example.org/next', redirectedRequestId='1'))
    await guard.on_paused(event('3', 'https://example.net/no', redirectedRequestId='2'))
    assert robots.urls == ['https://example.com/', 'https://example.org/next']
    assert [n for n, _ in cdp.calls] == ['Fetch.continueRequest', 'Fetch.continueRequest', 'Fetch.failRequest']
    assert guard.blocked
    with pytest.raises(RuntimeError):
        guard.ensure_allowed()


@pytest.mark.anyio
@pytest.mark.parametrize('result', [False, TimeoutError('secret must not escape')])
async def test_robots_failure_blocks_before_network(result):
    cdp = CDP()
    guard = NavigationGuard(cdp, Robots(result), main_frame='main', max_redirects=5)
    await guard.on_paused(event())
    assert cdp.calls[0][0] == 'Fetch.failRequest'
    assert guard.blocked


@pytest.mark.anyio
async def test_outbound_identity_is_honest_and_credentials_removed():
    cdp = CDP()
    guard = NavigationGuard(cdp, Robots(), main_frame='main', max_redirects=0)
    await guard.on_paused(event())
    headers = {x['name'].lower(): x['value'] for x in cdp.calls[0][1]['headers']}
    assert headers == {'accept': 'text/html', 'user-agent': 'XiaowaAssistant/1.0'}
    with pytest.raises(RuntimeError):
        guard.ensure_allowed()  # Request sent is not proof of a verified response.
    await guard.on_paused(event(responseStatusCode=200, responseStatusText="OK", responseHeaders=[]))
    guard.ensure_allowed()


@pytest.mark.anyio
async def test_csp_blocks_frames_workers_and_scripts_before_document_parses():
    cdp = CDP()
    guard = NavigationGuard(cdp, Robots(), main_frame='main', max_redirects=0)
    await guard.on_paused(event())
    await guard.on_paused(event(responseStatusCode=200, responseStatusText='OK', responseHeaders=[{'name': 'Content-Type', 'value': 'text/html'}, {'name': 'Content-Security-Policy', 'value': 'default-src *'}]))
    method, params = cdp.calls[-1]
    assert method == 'Fetch.continueResponse'
    policies = [h['value'] for h in params['responseHeaders'] if h['name'].lower() == 'content-security-policy']
    assert len(policies) == 2  # additional policy only restricts the original
    assert "frame-src 'none'" in policies[-1]
    assert "worker-src 'none'" in policies[-1]
    assert "script-src 'none'" in policies[-1]


@pytest.mark.anyio
async def test_images_are_skipped_without_failing_document_but_iframe_fails():
    cdp = CDP()
    guard = NavigationGuard(cdp, Robots(), main_frame='main', max_redirects=5)
    await guard.on_paused(event(resourceType='Image'))
    assert not guard.blocked
    await guard.on_paused(event(frameId='child'))
    assert guard.blocked
    assert all(n == 'Fetch.failRequest' for n, _ in cdp.calls)


@pytest.mark.anyio
async def test_meta_navigation_also_counts_toward_limit():
    cdp = CDP()
    guard = NavigationGuard(cdp, Robots(), main_frame='main', max_redirects=0)
    await guard.on_paused(event())
    await guard.on_paused(event('2', 'https://example.com/refresh'))
    assert guard.blocked
    assert cdp.calls[-1][0] == 'Fetch.failRequest'


@pytest.mark.anyio
async def test_final_response_proof_uses_last_redirect_target():
    cdp = CDP()
    guard = NavigationGuard(cdp, Robots(), main_frame="main", max_redirects=1)
    await guard.on_paused(event())
    await guard.on_paused(event(responseStatusCode=301, responseStatusText="Moved", responseHeaders=[{"name":"Location", "value":"https://example.org/final"}]))
    await guard.on_paused(event("2", "https://example.org/final", redirectedRequestId="1"))
    await guard.on_paused(event("2", "https://example.org/final", responseStatusCode=200, responseStatusText="OK", responseHeaders=[{"name":"Content-Type", "value":"text/html"}, {"name":"X-Xiaowa-Public-Policy", "value":"untrusted"}]))
    guard.ensure_allowed()
    assert guard.final_status == 200
    assert guard.final_url == "https://example.org/final"
    assert guard.final_headers == {"content-type":"text/html"}


@pytest.mark.anyio
async def test_http2_without_reason_phrase_does_not_send_invalid_empty_override():
    cdp = CDP()
    guard = NavigationGuard(cdp, Robots(), main_frame="main", max_redirects=0)
    await guard.on_paused(event())
    await guard.on_paused(event(responseStatusCode=200, responseStatusText="", responseHeaders=[]))
    assert "responsePhrase" not in cdp.calls[-1][1]
    guard.ensure_allowed()
