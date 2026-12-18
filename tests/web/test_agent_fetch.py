"""Public retrieval uses independent searches and query-specific reading windows."""
from __future__ import annotations

import asyncio
import threading
from dataclasses import replace

import httpx
import pymupdf
import pytest

from tests.web.helpers import make_settings
from tests.web.test_evidence_pipeline import FakeCrawler, FakeSearch, _page
from tests.web.test_legacy_runner import _request
from xiaowo_web.chat.runner import LegacyQaRunner
from xiaowo_web.evidence import pipeline as retrieval
from xiaowo_web.evidence.models import SearchHit
from xiaowo_web.evidence.url_security import UrlGuard


GUIDE = "https://lib.ustc.edu.cn/guide.html"
TITLE = "图书馆借阅指南"
BODY = "图书馆借阅指南。新读者请携带校园卡前往图书馆一楼服务台办理借阅手续。"


def _pipeline(tmp_path, body=BODY, *, urls=(GUIDE,)):
    return retrieval.EvidencePipeline(
        make_settings(tmp_path),
        FakeSearch([SearchHit(TITLE, url) for url in urls]),
        FakeCrawler({url: replace(_page(url, body), title=TITLE) for url in urls}),
        url_guard=UrlGuard(lambda *_: ["8.8.8.8"]), extractor=None,
    )


def test_concurrent_questions_share_download_but_select_different_windows(tmp_path):
    filler = "无关内容。\n" * 2500
    pipe = _pipeline(tmp_path, f"{filler}星空计划由甲负责。\n{filler}海洋课题由乙负责。\n{filler}")
    original = pipe.crawler.crawl

    async def slow(url):
        await asyncio.sleep(0.03)
        return await original(url)

    async def run():
        pipe.crawler.crawl = slow
        return await asyncio.gather(pipe.retrieve("星空计划"), pipe.retrieve("海洋课题"))

    first, second = asyncio.run(run())
    assert sorted(pipe.search.queries) == ["星空计划", "海洋课题"]
    assert pipe.crawler.crawled == [GUIDE]
    left = first["sources"][0]["excerpt"]
    right = second["sources"][0]["excerpt"]
    assert "甲负责" in left and "乙负责" not in left
    assert "乙负责" in right and "甲负责" not in right

    def graph(*_, **kwargs):
        return {"answer": "星空计划由甲负责【W1】，海洋课题由乙负责【W2】。", "unified": True,
                "web_sources": [{**result["sources"][0], "citation_marker": marker}
                                for result, marker in [(first, "【W1】"), (second, "【W2】"), (first, "【W3】")]]}

    runner = LegacyQaRunner(graph)
    try:
        bundle = asyncio.run(runner.run(_request()))
    finally:
        runner.close()
    source, = bundle.sources
    assert bundle.markdown == "星空计划由甲负责[1]，海洋课题由乙负责[1]。"
    assert len(source["excerpt"]) <= 10_000 and source["excerpt_truncated"]
    assert source["excerpt"].count("甲负责") == source["excerpt"].count("乙负责") == 1


def test_reader_joining_during_excerpt_selection_reuses_download(tmp_path, monkeypatch):
    pipe = _pipeline(tmp_path)
    selecting, release = threading.Event(), threading.Event()
    select = pipe._public_source

    def slow_selection(record, citation, query):
        if query == "借阅流程":
            selecting.set()
            assert release.wait(2)
        return select(record, citation, query)

    async def run():
        session = pipe.new_fetch_session()
        first = asyncio.create_task(pipe.retrieve("借阅流程", fetches=session))
        try:
            assert await asyncio.to_thread(selecting.wait, 1)
            pipe.search.hits = [SearchHit(TITLE, GUIDE + "?utm_source=fixture#top")]
            await pipe.retrieve("借阅条件", fetches=session)
        finally:
            release.set()
            await first

    monkeypatch.setattr(pipe, "_public_source", slow_selection)
    asyncio.run(run())
    assert pipe.crawler.crawled == [GUIDE]


def test_legacy_runner_reuses_dynamic_page_only_within_one_question(tmp_path):
    pipe = _pipeline(tmp_path)

    def graph(_question, *, public_search, **_):
        for query in ("图书馆今天通知", "图书馆最新通知"):
            assert public_search(query)["sources"][0]["excerpt"] == BODY
        return {"answer": "已查阅。", "unified": True}

    runner = LegacyQaRunner(graph, public_pipeline=pipe)
    try:
        for run in ("a", "b"):
            asyncio.run(runner.run(replace(_request(), run_id=run, effective_mode="web", question="图书馆今天通知")))
    finally:
        runner.close()
    assert len(pipe.search.queries) == 4
    assert pipe.crawler.crawled == [GUIDE, GUIDE]


def test_stable_public_page_expires_and_freshness_bypasses_cache(tmp_path, monkeypatch):
    pipe = _pipeline(tmp_path)
    now = 1000.0
    monkeypatch.setattr(retrieval, "monotonic", lambda: now)

    async def run():
        nonlocal now
        first = await pipe.retrieve(TITLE)
        now_text = first["sources"][0]["fetched_at"]
        now += 299
        second = await pipe.retrieve("图书馆借阅手续")
        assert pipe.crawler.crawled == [GUIDE]
        assert "cache" in second["sources"][0]["tags"]
        assert second["sources"][0]["fetched_at"] == now_text
        now += 1
        await pipe.retrieve(TITLE)
        assert pipe.crawler.crawled == [GUIDE] * 2
        await pipe.retrieve("图书馆最新借阅指南")

    asyncio.run(run())
    assert pipe.crawler.crawled == [GUIDE] * 3


@pytest.mark.parametrize("update", [
    {"markdown": BODY + " token=synthetic"},
    {"markdown": BODY + " 13900000000"},
    {"title": "今日开馆通知"},
    {"truncated": True},
])
def test_incomplete_sensitive_or_volatile_material_is_not_cached(tmp_path, update):
    pipe = _pipeline(tmp_path)
    clean = pipe.crawler.pages[GUIDE]
    pipe.crawler.pages[GUIDE] = replace(clean, **update)

    async def run():
        await pipe.retrieve(TITLE)
        pipe.crawler.pages[GUIDE] = clean
        return await pipe.retrieve(TITLE)

    second = asyncio.run(run())
    assert pipe.crawler.crawled == [GUIDE, GUIDE]
    assert second["sources"][0]["excerpt"] == BODY


def test_cache_and_pending_downloads_never_bypass_query_or_address_checks(tmp_path):
    pipe = _pipeline(tmp_path)

    async def run():
        await pipe.retrieve(TITLE)
        assert (await pipe.retrieve("我的成绩"))["outcome"] == "unsupported"
        pipe.url_guard = UrlGuard(lambda *_: ["127.0.0.1"])
        assert not (await pipe.retrieve(TITLE))["sources"]

    asyncio.run(run())
    assert pipe.search.queries == [TITLE, TITLE]
    assert pipe.crawler.crawled == [GUIDE]


def test_failed_fetch_can_retry_in_same_question(tmp_path):
    pipe = _pipeline(tmp_path)

    async def run():
        fetches = pipe.new_fetch_session()
        page = pipe.crawler.pages.pop(GUIDE)
        first = await pipe.retrieve(TITLE, fetches=fetches)
        assert first["sources"][0]["excerpt_kind"] == "link_only"
        pipe.crawler.pages[GUIDE] = page
        return await pipe.retrieve(TITLE, fetches=fetches)

    second = asyncio.run(run())
    assert second["sources"][0]["excerpt"] == BODY
    assert pipe.crawler.crawled == [GUIDE, GUIDE]


def test_enough_official_evidence_does_not_wait_for_slow_third_party(tmp_path):
    slow = "https://example.org/supplement"
    pipe = _pipeline(tmp_path, urls=(GUIDE, slow))
    started, stopped = asyncio.Event(), asyncio.Event()

    async def crawl(url):
        if url == slow:
            started.set()
            try:
                await asyncio.Future()
            finally:
                stopped.set()
        await started.wait()
        return pipe.crawler.pages[url]

    pipe.crawler.crawl = crawl
    result = asyncio.run(asyncio.wait_for(pipe.retrieve(TITLE), 1))
    assert result["sources"][0]["excerpt"] == BODY
    assert stopped.is_set()
    assert result["outcome"] == "ok" and len(result["sources"]) == 1
    assert not any("仅标题" in note for note in result["limitations"])


@pytest.mark.parametrize("different", [True, False], ids=["disagreement", "unrelated"])
def test_conflicting_or_irrelevant_official_text_keeps_supplement(tmp_path, different):
    other, supplement = "https://www.ustc.edu.cn/guide", "https://example.org/reference"
    pipe = _pipeline(tmp_path, urls=(GUIDE, other, supplement))
    for url in (GUIDE, other):
        body = BODY if different else "与此问题无关的招生公告。" * 10
        if url == other:
            body = body.replace("一楼", "二楼")
        pipe.crawler.pages[url] = _page(url, body)
    original = pipe.crawler.crawl

    async def crawl(url):
        if url == supplement:
            await asyncio.sleep(0.04)
        return await original(url)

    pipe.crawler.crawl = crawl
    sources = asyncio.run(pipe.retrieve(TITLE))["sources"]
    assert [s["excerpt_kind"] for s in sources] == ["web_page"] * 3


@pytest.mark.parametrize("cancel_all", [True, False])
def test_cancellation_only_stops_fetch_when_last_reader_leaves(tmp_path, cancel_all):
    pipe = _pipeline(tmp_path)
    started, stopped, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def crawl(url):
        pipe.crawler.crawled.append(url)
        started.set()
        try:
            await release.wait()
            return pipe.crawler.pages[url]
        finally:
            stopped.set()

    async def run():
        pipe.crawler.crawl = crawl
        tasks = [asyncio.create_task(pipe.retrieve(TITLE)) for _ in range(2)]
        await started.wait()
        await asyncio.sleep(0.03)
        tasks[0].cancel()
        with pytest.raises(asyncio.CancelledError):
            await tasks[0]
        assert not stopped.is_set()
        if cancel_all:
            tasks[1].cancel()
            with pytest.raises(asyncio.CancelledError):
                await tasks[1]
        else:
            release.set()
            result = await tasks[1]
            assert result["sources"][0]["excerpt"] == BODY
        assert stopped.is_set()

    asyncio.run(asyncio.wait_for(run(), 2))
    assert pipe.crawler.crawled == [GUIDE]


@pytest.mark.parametrize("parallel", [True, False])
def test_same_pdf_is_downloaded_once_and_page_selection_is_per_reader(tmp_path, monkeypatch, parallel):
    url = "https://lib.ustc.edu.cn/manual.pdf"
    pipe = _pipeline(tmp_path, urls=(url,))
    with pymupdf.open() as doc:
        for name in ("Library rules.", "Borrowing conditions."):
            doc.new_page().insert_text((30, 30), name)
        data = doc.tobytes()
    downloads = []

    async def fetch(_self, request):
        downloads.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        await asyncio.sleep(0.03)
        return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=data)

    async def run():
        session = pipe.new_fetch_session()
        reads = (pipe.retrieve("借阅手册", requested_url=url, requested_page=n, fetches=session) for n in (1, 2))
        return await asyncio.gather(*reads) if parallel else [await read for read in reads]

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", fetch)
    first, second = asyncio.run(run())
    assert downloads == ["/robots.txt", "/manual.pdf"]
    for i, (result, text) in enumerate(((first, "Library rules."), (second, "Borrowing conditions.")), 1):
        assert result["sources"][0]["excerpt"] == f"〔PDF 文件第 {i} 页〕\n{text}"


def test_pdf_cache_is_limited_to_one_question_and_total_byte_budget(tmp_path, monkeypatch):
    urls = ["https://lib.ustc.edu.cn/one.pdf", "https://lib.ustc.edu.cn/two.pdf"]
    pipe = _pipeline(tmp_path, urls=urls)
    with pymupdf.open() as doc:
        doc.new_page().insert_text((30, 30), "Library rules.")
        data = doc.tobytes()
    downloads = []

    async def fetch(_self, request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        downloads.append(request.url.path)
        return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=data)

    async def run():
        first = pipe.new_fetch_session()
        for session in (first, first, pipe.new_fetch_session()):
            result = await pipe.retrieve("借阅手册", fetches=session)
            assert [s["excerpt"] for s in result["sources"]] == ["Library rules."] * 2

    monkeypatch.setattr(retrieval, "_PDF_MAX_BYTES", len(data))
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", fetch)
    asyncio.run(run())
    assert downloads == ["/one.pdf", "/two.pdf", "/two.pdf", "/one.pdf", "/two.pdf"]
