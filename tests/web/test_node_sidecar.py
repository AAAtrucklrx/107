"""Node evidence integration must preserve privacy, proof and provider isolation."""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import importlib.util
import json

import httpx
import pytest

from tests.web.helpers import make_settings
from tests.web.test_evidence_pipeline import FakeCrawler, FakeSearch, FixedExtractor, ScriptedRewriter, _page
from xiaowo_web.evidence.clients import SidecarContractError
from xiaowo_web.evidence.models import ExtractedClaim, ExtractedEvidence, SearchHit
from xiaowo_web.evidence.pipeline import EvidencePipeline
from xiaowo_web.evidence.url_security import UrlGuard
from xiaowo_web.settings import SettingsError


BASE = "http://127.0.0.1:11300"
URL = "https://www.teach.ustc.edu.cn/notice/public.html"
TEXT = "教务处公告明确说明，退课需要在规定期限内通过教务系统提交申请。"


def _module():
    assert importlib.util.find_spec("xiaowo_web.evidence.sidecar_client") is not None, "Node adapter is not implemented"
    return importlib.import_module("xiaowo_web.evidence.sidecar_client")


def _health():
    return {"status": "ok", "ready": True,
            "search": {"ready": True, "provider": "deepseek"},
            "fetch": {"ready": True, "egress_protection": True, "robots": True,
                      "allow_internal_urls": False, "peer_ip_verification": True}}


def _fetch():
    return {"url": URL, "finalUrl": URL, "title": "教务处公告", "status": 200,
            "contentType": "text/html", "markdown": TEXT, "bytes": 300,
            "truncated": False, "untrusted": True, "tookMs": 20,
            "robots_allowed": True, "peer_ip_verified": True}


def test_node_enabled_ignores_unused_legacy_credentials_and_urls(tmp_path):
    settings = make_settings(tmp_path, extra={
        "XIAOWO_WEB_SEARCH_ENABLED": "true", "XIAOWO_WEB_SIDECAR_ENABLED": "true",
        "XIAOWO_SEARCH_PROVIDER": "baidu", "XIAOWO_CRAWL4AI_URL": "https://unused.invalid/path",
    })
    assert settings.web_sidecar_url == BASE
    assert settings.web_sidecar_search_timeout_seconds == 45
    assert settings.web_sidecar_fetch_timeout_seconds == 20


@pytest.mark.parametrize("url", ["https://example.com", "http://localhost:11300/private", "http://127.0.0.1:11300?secret=x"])
def test_node_endpoint_rejects_unapproved_targets(tmp_path, url):
    with pytest.raises(SettingsError):
        make_settings(tmp_path, extra={"XIAOWO_WEB_SIDECAR_ENABLED": "true", "XIAOWO_WEB_SIDECAR_URL": url})


@pytest.mark.parametrize("truncated", [False, True])
def test_node_search_and_fetch_map_only_proved_public_results(truncated):
    async def run():
        seen = []
        async def handler(request):
            seen.append(request.url.path)
            assert "cookie" not in request.headers and "authorization" not in request.headers
            if request.url.path == "/health":
                return httpx.Response(200, json=_health())
            if request.url.path == "/v1/search":
                assert json.loads(request.content) == {"query": "科大退课流程", "maxResults": 5}
                return httpx.Response(200, json={"provider": "deepseek", "truncated": False, "tookMs": 15,
                    "results": [{"title": "公告", "url": URL, "snippet": TEXT, "publishedAt": "2026-10-28"}]})
            assert request.url.path == "/v1/fetch"
            assert json.loads(request.content) == {"url": URL, "maxBytes": 5000000, "timeoutMs": 20000}
            return httpx.Response(200, json={**_fetch(), "truncated": truncated})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            search = _module().NodeSearchClient(BASE, client=client)
            fetch = _module().NodeFetchClient(BASE, client=client)
            assert await search.health()
            batch = await search.search("科大退课流程", limit=5)
            page = await fetch.crawl(URL)
            assert batch.hits[0].engine == "deepseek" and batch.hits[0].snippet == TEXT
            assert page.truncated is truncated
            assert page.markdown == TEXT and page.title == "教务处公告"
            assert page.content_hash == hashlib.sha256(TEXT.encode()).hexdigest()
            assert page.robots_allowed and page.peer_ip_verified
            assert set(seen) == {"/health", "/v1/search", "/v1/fetch"}
    asyncio.run(run())


@pytest.mark.parametrize(("requested", "final", "allowed"), [
    ("http://cs.ustc.edu.cn/a", "https://cs.ustc.edu.cn/b", True),
    ("http://cs.ustc.edu.cn:80/a", "https://cs.ustc.edu.cn:443/b", True),
    ("http://例子.example/a", "https://xn--fsqu00a.example/b", True),
    ("http://[2606:4700:4700:0:0:0:0:1111]/a", "https://[2606:4700:4700::1111]/b", True),
    ("http://cs.ustc.edu.cn/a", "https://other.ustc.edu.cn/b", False),
    ("https://cs.ustc.edu.cn/a", "http://cs.ustc.edu.cn/b", False),
    ("http://cs.ustc.edu.cn:443/a", "https://cs.ustc.edu.cn/b", False),
    ("http://cs.ustc.edu.cn/a", "https://cs.ustc.edu.cn:80/b", False),
    ("http://cs.ustc.edu.cn:0/a", "https://cs.ustc.edu.cn/b", False),
    ("http://cs.ustc.edu.cn:443/a", "http://cs.ustc.edu.cn:443/b", False),
    ("https://cs.ustc.edu.cn:80/a", "https://cs.ustc.edu.cn:80/b", False),
])
def test_node_fetch_validates_https_upgrade(requested, final, allowed):
    def handler(request):
        payload = _health() if request.url.path == "/health" else {**_fetch(), "url": requested, "finalUrl": final}
        return httpx.Response(200, json=payload)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            fetch = _module().NodeFetchClient(BASE, client=client)
            if allowed:
                page = await fetch.crawl(requested)
                assert (page.requested_url, page.final_url) == (requested, final)
            else:
                with pytest.raises(SidecarContractError):
                    await fetch.crawl(requested)

    asyncio.run(run())


@pytest.mark.parametrize("change", [
    {"untrusted": False}, {"truncated": 1}, {"truncated": None}, {"truncated": "true"}, {"robots_allowed": False},
    {"peer_ip_verified": False}, {"contentType": "application/pdf"},
    {"bytes": 5000001}, {"status": 429}, {"finalUrl": "http://127.0.0.1/private"},
])
def test_node_fetch_rejects_unproved_or_incomplete_pages(change):
    async def run():
        async def handler(request):
            return httpx.Response(200, json=_health() if request.url.path == "/health" else {**_fetch(), **change})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(SidecarContractError):
                await _module().NodeFetchClient(BASE, client=client).crawl(URL)
    asyncio.run(run())


def test_node_health_fails_when_fetch_proof_missing():
    async def run():
        payload = _health()
        del payload["fetch"]["peer_ip_verification"]
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload))) as client:
            assert await _module().NodeFetchClient(BASE, client=client).health() is False
    asyncio.run(run())


@pytest.mark.parametrize("status,want_calls", [(502, 1), (429, 1), (200, 2)])
def test_node_retries_transport_once_but_never_provider_responses(status, want_calls):
    async def run():
        calls = 0
        async def handler(request):
            nonlocal calls
            calls += 1
            if status == 200 and calls == 1:
                raise httpx.ConnectError("connection unavailable", request=request)
            return httpx.Response(status, json={"provider": "deepseek", "truncated": False, "results": []})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = _module().NodeSearchClient(BASE, client=client)
            if status == 200:
                assert (await adapter.search("科大退课流程")).hits == []
            else:
                with pytest.raises(SidecarContractError):
                    await adapter.search("科大退课流程")
            assert calls == want_calls
    asyncio.run(run())


def test_node_pipeline_uses_fetch_instead_of_baidu_shortcuts_and_blocks_personal_queries(tmp_path):
    async def run():
        settings = make_settings(tmp_path, extra={"XIAOWO_WEB_SIDECAR_ENABLED": "true",
            "XIAOWO_SEARCH_PROVIDER": "baidu", "XIAOWO_WEB_ANSWER_MODE": "pure", "XIAOWO_WEB_QUERY_REWRITE": "false"})
        source_id = "s-" + hashlib.sha256(URL.encode()).hexdigest()[:12]
        class Search(FakeSearch):
            async def references_only(self, *args, **kwargs):
                pytest.fail("Node route reached legacy references_only")
        class Wechat:
            async def collect(self, *args, **kwargs):
                pytest.fail("Node route reached legacy Wechat")
        search = Search([SearchHit("公告", URL)])
        crawler = FakeCrawler({URL: _page(URL, TEXT)})
        pipeline = EvidencePipeline(settings, search, crawler,
            url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]), wechat=Wechat(),
            extractor=FixedExtractor([ExtractedClaim(TEXT, (ExtractedEvidence(source_id, "supports", TEXT),))]))
        answer = await pipeline.answer("中国科大退课流程是什么")
        assert answer.terminal_reason == "web_evidence_confirmed"
        assert crawler.crawled == [URL]
        before = len(search.queries)
        private = await pipeline.answer("我的成绩是多少", profile={"student_id": "PB25111691"})
        assert private.terminal_reason == "PERSONAL_QUERY"
        assert len(search.queries) == before
    asyncio.run(run())


def test_app_node_path_does_not_construct_any_legacy_provider(tmp_path, monkeypatch):
    from xiaowo_web import main
    def forbidden(*args, **kwargs):
        pytest.fail("Node enabled but a legacy provider was constructed")
    for name in ("BaiduSearchClient", "BochaWebSearchClient", "SearxngClient", "Crawl4AiClient", "WechatClient"):
        monkeypatch.setattr(main, name, forbidden)
    settings = make_settings(tmp_path, extra={"XIAOWO_WEB_SEARCH_ENABLED": "true",
        "XIAOWO_WEB_SIDECAR_ENABLED": "true", "XIAOWO_SEARCH_PROVIDER": "baidu", "XIAOWO_SHADOW_COMPARE": "true"})
    app = main.create_app(settings)
    pipeline = app.state.evidence_pipeline
    assert isinstance(pipeline.search, _module().NodeSearchClient)
    assert isinstance(pipeline.crawler, _module().NodeFetchClient)
    assert pipeline.wechat is None
    assert app.state.chat_manager.runner.public_pipeline is pipeline
    assert not hasattr(app.state.chat_manager.runner, "shadow")
    asyncio.run(app.state.chat_manager.close())


def test_disabled_node_preserves_explicit_legacy_config(tmp_path):
    from xiaowo_web import main
    from xiaowo_web.evidence.clients import SearxngClient, Crawl4AiClient
    settings = make_settings(tmp_path, extra={"XIAOWO_WEB_SEARCH_ENABLED": "true"})
    app = main.create_app(settings)
    assert isinstance(app.state.evidence_pipeline.search, SearxngClient)
    assert isinstance(app.state.evidence_pipeline.crawler, Crawl4AiClient)
    asyncio.run(app.state.chat_manager.close())


def test_worker_builds_node_fetcher_without_legacy_crawler(tmp_path, monkeypatch):
    from xiaowo_web.worker import __main__ as worker
    def forbidden(*args, **kwargs):
        pytest.fail("Node worker attempted a legacy crawler")
    monkeypatch.setattr(worker, "Crawl4AiClient", forbidden)
    settings = make_settings(tmp_path, extra={"XIAOWO_WEB_SIDECAR_ENABLED": "true"})
    assert hasattr(worker, "_build_crawler"), "Worker still constructs Crawl4AI unconditionally"
    crawler = worker._build_crawler(settings)
    assert isinstance(crawler, _module().NodeFetchClient)
    asyncio.run(crawler.close())


def test_sentinel_node_uses_nonbillable_health_not_legacy_or_search(tmp_path, monkeypatch):
    from deploy.server import sentinel
    from xiaowo_web.settings import WebSettings
    settings = make_settings(tmp_path, extra={"XIAOWO_WEB_SEARCH_ENABLED": "true", "XIAOWO_WEB_SIDECAR_ENABLED": "true"})
    monkeypatch.setattr(WebSettings, "from_env", lambda: settings)
    def forbidden(*args, **kwargs):
        pytest.fail("Sentinel called a legacy provider")
    monkeypatch.setattr(sentinel.requests, "get", forbidden)
    requests = []
    async def handler(request):
        requests.append(request.url.path)
        return httpx.Response(200, json=_health())
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    real_class = _module().NodeSearchClient
    monkeypatch.setattr(_module(), "NodeSearchClient", lambda *a, **kw: real_class(*a, **kw, client=client))
    assert sentinel._search_once() == (True, -1)
    assert requests == ["/health"]
    asyncio.run(client.aclose())


@pytest.mark.parametrize("payload", [
    {"provider": "other", "truncated": False, "results": []},
    {"provider": "deepseek", "truncated": False, "results": {}},
    {"provider": "deepseek", "truncated": False, "results": [{"title": "A", "url": URL, "snippet": 123}]},
    {"provider": "deepseek", "truncated": False, "results": [{"title": "A", "url": "file:///secret", "snippet": ""}]},
])
def test_node_search_rejects_malformed_contract(payload):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=payload))) as client:
            with pytest.raises(SidecarContractError):
                await _module().NodeSearchClient(BASE, client=client).search("公开查询")
    asyncio.run(run())


def test_node_failure_does_not_retry_empty_result_or_call_other_channels(tmp_path):
    async def run():
        settings = make_settings(tmp_path, extra={"XIAOWO_WEB_SIDECAR_ENABLED": "true",
            "XIAOWO_WEB_QUERY_REWRITE": "false", "XIAOWO_WEB_SEARCH_ROUNDS": "1"})
        search = FakeSearch([])
        crawler = FakeCrawler({})
        pipeline = EvidencePipeline(settings, search, crawler, extractor=FixedExtractor([]))
        answer = await pipeline.answer("公开查询")
        assert answer.terminal_reason == "EVIDENCE_INSUFFICIENT"
        assert search.queries == ["公开查询"]
        assert crawler.crawled == []
    asyncio.run(run())


def test_node_public_budget_reports_active_provider_timeout(tmp_path):
    from fastapi.testclient import TestClient
    from tests.web.helpers import ImmediateRunner
    from xiaowo_web.main import create_app
    settings = make_settings(tmp_path, extra={"XIAOWO_WEB_SIDECAR_ENABLED": "true",
        "XIAOWO_WEB_SIDECAR_SEARCH_TIMEOUT_SECONDS": "45", "XIAOWO_WEB_SIDECAR_FETCH_TIMEOUT_SECONDS": "20"})
    with TestClient(create_app(settings, runner=ImmediateRunner())) as client:
        budgets = client.get("/api/v1/config/public").json()["time_budget_seconds"]
        assert budgets["search"] == 45
        assert budgets["evidence"] == 65


def test_school_sso_cookie_is_rejected_before_search(tmp_path):
    async def run():
        settings = make_settings(tmp_path, extra={"XIAOWO_WEB_SIDECAR_ENABLED": "true",
            "XIAOWO_WEB_QUERY_REWRITE": "false", "XIAOWO_WEB_SEARCH_ROUNDS": "1"})
        search = FakeSearch([])
        pipeline = EvidencePipeline(settings, search, FakeCrawler({}), extractor=FixedExtractor([]))
        answer = await pipeline.answer("帮我查 SOURCEID_TGC=synthetic-secret 的问题")
        assert answer.terminal_reason == "WEB_QUERY_UNSAFE"
        assert search.queries == []
    asyncio.run(run())


@pytest.mark.parametrize("failure", [httpx.ReadError, httpx.ReadTimeout, httpx.WriteError, httpx.RemoteProtocolError])
def test_search_does_not_repeat_paid_turn_after_request_was_sent(failure):
    async def run():
        calls = 0
        async def handler(request):
            nonlocal calls
            calls += 1
            raise failure("synthetic transport failure", request=request)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(SidecarContractError):
                await _module().NodeSearchClient(BASE, client=client).search("科大退课流程")
        assert calls == 1
    asyncio.run(run())


@pytest.mark.parametrize("credential", [
    "SOURCEID_TGC: synthetic-value",
    '{"SOURCEID_TGC":"synthetic-value"}',
    '[{"name":"SOURCEID_TGC","value":"synthetic-value","domain":"id.ustc.edu.cn"}]',
    '{"CASTGC":"synthetic-value"}',
    '{"JSESSIONID":"synthetic-value"}',
    '{"jw_session":"synthetic-value"}',
    '{"xiaowo_jw":"synthetic-value"}',
    '{"SESSION":"synthetic-value"}',
    '[{"name":"SESSION","value":"synthetic-value","domain":"jw.ustc.edu.cn"}]',
    '{"rememberToken":"synthetic-value"}',
    'TGT-synthetic-value',
])
def test_school_cookie_representations_never_dispatch_search(tmp_path, credential):
    async def run():
        settings = make_settings(tmp_path, extra={"XIAOWO_WEB_SIDECAR_ENABLED": "true",
            "XIAOWO_WEB_QUERY_REWRITE": "false", "XIAOWO_WEB_SEARCH_ROUNDS": "1"})
        search = FakeSearch([])
        pipeline = EvidencePipeline(settings, search, FakeCrawler({}), extractor=FixedExtractor([]))
        answer = await pipeline.answer("科大退课 " + credential)
        assert answer.terminal_reason == "WEB_QUERY_UNSAFE"
        assert search.queries == []
    asyncio.run(run())


@pytest.mark.parametrize("node_enabled,wanted", [
    (True, ["z-policy", "m-policy", "a-news"]),
    (False, ["a-news", "m-policy", "z-policy"]),
])
def test_node_preserves_provider_relevance_order_within_trust_tier(tmp_path, monkeypatch, node_enabled, wanted):
    # The provider's top policy result must not lose to a-news alphabetically;
    # a general website still cannot displace an audited official source.
    monkeypatch.setattr("knowledge.reranker.rerank", lambda _q, docs, _n: list(range(len(docs))))
    urls = [f"https://www.teach.ustc.edu.cn/{name}.html" for name in ("z-policy", "m-policy", "a-news")]
    hits = [SearchHit("普通来源", "https://example.com/general.html")]
    hits += [SearchHit("公开教务资料", url) for url in urls]
    pages = {hit.url: _page(hit.url, TEXT) for hit in hits}
    pipeline = EvidencePipeline(make_settings(tmp_path, extra={
        "XIAOWO_WEB_SIDECAR_ENABLED": str(node_enabled).lower(), "XIAOWO_WEB_QUERY_REWRITE": "false",
        "XIAOWO_WEB_SEARCH_ROUNDS": "1"}), FakeSearch(hits), FakeCrawler(pages),
        url_guard=UrlGuard(lambda _h, _p: ["8.8.8.8"]), extractor=FixedExtractor([]))
    asyncio.run(pipeline.answer("科大公开教学规则"))
    assert pipeline.crawler.crawled == [f"https://www.teach.ustc.edu.cn/{name}.html" for name in wanted]


def test_node_skips_binary_and_normalized_duplicates_before_three_page_budget(tmp_path, monkeypatch):
    monkeypatch.setattr("knowledge.reranker.rerank", lambda _q, docs, _n: list(range(len(docs))))
    root = "https://www.teach.ustc.edu.cn/"
    urls = [root + name for name in ("a.PDF?download=1", "b%2Edocx", "policy.html#intro",
                                     "policy.html#contents", "second.html", "third.html")]
    wanted = [root + name for name in ("policy.html", "second.html", "third.html")]
    pages = {url: _page(url, TEXT) for url in wanted}
    pipeline = EvidencePipeline(make_settings(tmp_path, extra={"XIAOWO_WEB_SIDECAR_ENABLED": "true",
        "XIAOWO_WEB_QUERY_REWRITE": "false", "XIAOWO_WEB_SEARCH_ROUNDS": "1"}),
        FakeSearch([SearchHit("公开资料", url) for url in urls]), FakeCrawler(pages),
        url_guard=UrlGuard(lambda _h, _p: ["8.8.8.8"]), extractor=FixedExtractor([]))
    asyncio.run(pipeline.answer("科大公开教学规则"))
    assert pipeline.crawler.crawled == wanted


def test_node_all_binary_results_explain_supported_content_without_false_confirmation(tmp_path):
    urls = ["https://www.teach.ustc.edu.cn/policy.pdf", "https://www.teach.ustc.edu.cn/policy.docx"]
    crawler = FakeCrawler({})
    pipeline = EvidencePipeline(make_settings(tmp_path, extra={"XIAOWO_WEB_SIDECAR_ENABLED": "true",
        "XIAOWO_WEB_QUERY_REWRITE": "false", "XIAOWO_WEB_SEARCH_ROUNDS": "1"}),
        FakeSearch([SearchHit("政策附件", url) for url in urls]), crawler,
        url_guard=UrlGuard(lambda _h, _p: ["8.8.8.8"]), extractor=FixedExtractor([]))
    answer = asyncio.run(pipeline.answer("科大公开教学规则"))
    assert crawler.crawled == []
    assert answer.terminal_reason == "EVIDENCE_INSUFFICIENT" and answer.sources == []
    assert any("HTML" in note and "纯文本" in note for note in answer.limitations)


def test_node_keeps_semantic_reranker_before_fetch_budget(tmp_path, monkeypatch):
    monkeypatch.setattr("knowledge.reranker.rerank", lambda _q, docs, _n: list(reversed(range(len(docs)))))
    urls = [f"https://www.teach.ustc.edu.cn/{name}.html" for name in ("z-policy", "m-policy", "a-news", "b-news")]
    crawler = FakeCrawler({url: _page(url, TEXT) for url in urls})
    pipeline = EvidencePipeline(make_settings(tmp_path, extra={"XIAOWO_WEB_SIDECAR_ENABLED": "true",
        "XIAOWO_WEB_QUERY_REWRITE": "false", "XIAOWO_WEB_SEARCH_ROUNDS": "1"}),
        FakeSearch([SearchHit("公开资料", url) for url in urls]), crawler,
        url_guard=UrlGuard(lambda _h, _p: ["8.8.8.8"]), extractor=FixedExtractor([]))
    asyncio.run(pipeline.answer("科大公开教学规则"))
    assert crawler.crawled == [urls[3], urls[2], urls[1]]


@pytest.mark.parametrize("second_confirmed", [True, False])
def test_node_assessment_notes_describe_final_round_not_previous_failure(tmp_path, second_confirmed):
    source_id = "s-" + hashlib.sha256(URL.encode()).hexdigest()[:12]
    class TwoRoundExtractor:
        calls = 0
        async def extract(self, _question, _pages):
            self.calls += 1
            if self.calls == 2 and second_confirmed:
                return [ExtractedClaim(TEXT, (ExtractedEvidence(source_id, "supports", TEXT),))]
            return []
    extractor = TwoRoundExtractor()
    hits = [SearchHit("政策附件", "https://www.teach.ustc.edu.cn/policy.pdf"), SearchHit("教务规则", URL)]
    pipeline = EvidencePipeline(make_settings(tmp_path, extra={"XIAOWO_WEB_SIDECAR_ENABLED": "true",
        "XIAOWO_WEB_QUERY_REWRITE": "true", "XIAOWO_WEB_SEARCH_ROUNDS": "2"}),
        FakeSearch(hits), FakeCrawler({URL: _page(URL, TEXT)}),
        url_guard=UrlGuard(lambda _h, _p: ["8.8.8.8"]), extractor=extractor,
        rewriter=ScriptedRewriter([["首次公开查询", "追加公开查询"]]))
    answer = asyncio.run(pipeline.answer("科大退课规则是什么"))
    assert extractor.calls == 2
    assert answer.terminal_reason == ("web_evidence_confirmed" if second_confirmed else "EVIDENCE_INSUFFICIENT")
    # The provider's HTML-only constraint remains true across rounds. The first
    # round's failure is not a limitation on a subsequently confirmed answer.
    assert any("HTML" in note and "纯文本" in note for note in answer.limitations)
    final_failures = [note for note in answer.limitations if "尚无声明达到" in note]
    assert len(final_failures) == (0 if second_confirmed else 1)
