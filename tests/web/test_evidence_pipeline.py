"""Pipeline-level confirmation, insufficiency, and redirect safety."""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pymupdf
import pytest

from services.session_ctx import QaCancelled
from tests.web.helpers import make_settings
from xiaowo_web.evidence.models import (
    CrawledPage,
    ExtractedClaim,
    ExtractedEvidence,
    SearchBatch,
    SearchHit,
)
from xiaowo_web.evidence.pipeline import EvidencePipeline
from xiaowo_web.evidence.rewrite import QueryRewriter
from xiaowo_web.evidence.url_security import UrlGuard


class FakeSearch:
    def __init__(self, hits: list[SearchHit], partial: bool = False) -> None:
        self.hits = hits
        self.partial = partial
        self.queries: list[str] = []

    async def search(self, query: str, *, limit: int = 10) -> SearchBatch:
        self.queries.append(query)
        return SearchBatch(self.hits[:limit], partial=self.partial)

    async def close(self) -> None:
        return None


class EmptyThenHitSearch:
    def __init__(self, second_hits: list[SearchHit]) -> None:
        self.second_hits = second_hits
        self.queries: list[str] = []
        self.calls = 0

    async def search(self, query: str, *, limit: int = 10) -> SearchBatch:
        self.queries.append(query)
        self.calls += 1
        if self.calls == 1:
            return SearchBatch([])
        return SearchBatch(self.second_hits[:limit])

    async def close(self) -> None:
        return None


class FakeCrawler:
    def __init__(self, pages: dict[str, CrawledPage], healthy: bool = True) -> None:
        self.pages = pages
        self.healthy = healthy
        self.crawled: list[str] = []

    async def health(self) -> bool:
        return self.healthy

    async def crawl(self, url: str) -> CrawledPage:
        self.crawled.append(url)
        return self.pages[url]

    async def close(self) -> None:
        return None


class FixedExtractor:
    def __init__(self, claims: list[ExtractedClaim]) -> None:
        self.claims = claims

    async def extract(self, _question: str, _pages) -> list[ExtractedClaim]:
        return self.claims


def _page(url: str, markdown: str, *, final_url: str | None = None, published_at: str = "2026-08-27") -> CrawledPage:
    return CrawledPage(
        requested_url=url,
        final_url=final_url or url,
        title="教务处公告",
        markdown=markdown,
        status_code=200,
        content_type="text/html",
        fetched_at=datetime.now(UTC).isoformat(),
        published_at=published_at,
        content_hash=hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
        robots_allowed=True,
        peer_ip_verified=True,
    )


class QueryAwareSearch:
    def __init__(self, hits_by_query: dict[str, list[SearchHit]]) -> None:
        self.hits_by_query = hits_by_query
        self.queries: list[str] = []

    async def search(self, query: str, *, limit: int = 10) -> SearchBatch:
        self.queries.append(query)
        return SearchBatch((self.hits_by_query.get(query) or [])[:limit])

    async def close(self) -> None:
        return None


class ScriptedRewriter:
    def __init__(self, results: list[list[str] | None]) -> None:
        self.results = list(results)
        self.calls = 0
        self.hints: list[bool] = []

    async def rewrite(self, _question: str, *, short_hint: bool = False) -> list[str] | None:
        self.calls += 1
        self.hints.append(short_hint)
        if self.results:
            return self.results.pop(0)
        return None


def test_rewritten_query_is_used_for_search(tmp_path) -> None:
    url = "https://www.teach.ustc.edu.cn/notice/notice-teaching/19339.html"
    markdown = "教务处公告明确说明，秋季学期选课通知的具体发布时间为九月一日。"
    source_id = "s-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    search = QueryAwareSearch({"科大 教务处 选课通知": [SearchHit("公告", url)]})
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        search,
        FakeCrawler({url: _page(url, markdown)}),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([ExtractedClaim(
            text="秋季学期选课通知的具体发布时间为九月一日。",
            evidence=(ExtractedEvidence(
                source_id=source_id,
                relation="supports",
                quote=markdown,
            ),),
        )]),
        rewriter=ScriptedRewriter([["科大 教务处 选课通知"]]),
    )

    answer = asyncio.run(pipeline.answer("请问中国科学技术大学2026年秋季学期本科生选课通知的具体发布时间？"))
    assert search.queries[0] == "科大 教务处 选课通知"
    assert answer.terminal_reason == "web_evidence_confirmed"


def test_second_round_searches_different_query_after_empty_first(tmp_path) -> None:
    url = "https://www.teach.ustc.edu.cn/notice/notice-teaching/20425.html"
    markdown = "教务处公告说明，选课通知已发布于教务处教学子栏目。"
    source_id = "s-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    search = QueryAwareSearch({"换词C": [SearchHit("公告", url)]})
    rewriter = ScriptedRewriter([["关键词A"], ["换词C"]])
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        search,
        FakeCrawler({url: _page(url, markdown)}),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([ExtractedClaim(
            text="选课通知已发布于教务处教学子栏目。",
            evidence=(ExtractedEvidence(
                source_id=source_id,
                relation="supports",
                quote=markdown,
            ),),
        )]),
        rewriter=rewriter,
    )

    answer = asyncio.run(pipeline.answer("请问中国科学技术大学2026年秋季庆典安排在什么时候？"))
    # 第一轮：关键词A（空）+ 退避重试一次；加轮提示改写得到 换词C 后再搜一次并确认。
    assert search.queries == ["关键词A", "关键词A", "换词C"]
    assert rewriter.hints == [False, True]
    assert answer.terminal_reason == "web_evidence_confirmed"


def test_official_site_query_is_used_on_second_round(tmp_path) -> None:
    url = "https://www.teach.ustc.edu.cn/notice/notice-teaching/20425.html"
    markdown = "教务处公告说明，选课通知已发布于教务处教学子栏目。"
    source_id = "s-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    site_query = "site:ustc.edu.cn 2026 选课"
    search = QueryAwareSearch({site_query: [SearchHit("公告", url)]})
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        search,
        FakeCrawler({url: _page(url, markdown)}),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([ExtractedClaim(
            text="选课通知已发布于教务处教学子栏目。",
            evidence=(ExtractedEvidence(
                source_id=source_id,
                relation="supports",
                quote=markdown,
            ),),
        )]),
        rewriter=ScriptedRewriter([["关键词A"]]),
    )

    answer = asyncio.run(pipeline.answer("请问中国科学技术大学2026年秋季学期本科生选课通知在哪里发布？"))
    assert search.queries == ["关键词A", "关键词A", site_query]
    assert answer.terminal_reason == "web_evidence_confirmed"


def test_empty_first_search_retries_once(tmp_path) -> None:
    url = "https://www.teach.ustc.edu.cn/notice/2"
    markdown = "教务处公告说明，本事项自二零二六年十月一日起执行。"
    source_id = "s-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    search = EmptyThenHitSearch([SearchHit("公告", url)])
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        search,
        FakeCrawler({url: _page(url, markdown)}),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([ExtractedClaim(
            text="本事项自二零二六年十月一日起执行。",
            evidence=(ExtractedEvidence(
                source_id=source_id,
                relation="supports",
                quote=markdown,
            ),),
        )]),
    )

    answer = asyncio.run(pipeline.answer("这项公开事项何时执行"))
    assert search.calls == 2
    assert answer.terminal_reason == "web_evidence_confirmed"


def test_official_quote_can_confirm_a_claim(tmp_path) -> None:
    url = "https://www.teach.ustc.edu.cn/notice/1"
    markdown = "教务处公告明确说明，本事项自二零二六年九月一日起执行。"
    source_id = "s-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        FakeSearch([SearchHit("公告", url)]),
        FakeCrawler({url: _page(url, markdown)}),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([ExtractedClaim(
            text="本事项自二零二六年九月一日起执行。",
            evidence=(ExtractedEvidence(
                source_id=source_id,
                relation="supports",
                quote=markdown,
            ),),
        )]),
    )

    answer = asyncio.run(pipeline.answer("这项公开事项何时执行"))
    assert answer.claims[0]["status"] == "confirmed"
    assert answer.terminal_reason == "web_evidence_confirmed"
    assert "[1]" in answer.markdown
    assert answer.sources[0]["level"] == "official_primary"
    assert answer.sources[0]["citation"] == 1
    assert len(answer.ingestion_candidates) == 1
    candidate = answer.ingestion_candidates[0]
    assert candidate["snapshot_text"] == markdown
    assert "question" not in candidate


def test_found_general_source_stays_insufficient_and_is_listed(tmp_path) -> None:
    url = "https://example.com/article"
    markdown = "一般网页中的公开背景材料，不能单独形成确定结论。"
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        FakeSearch([SearchHit("一般来源", url)], partial=True),
        FakeCrawler({url: _page(url, markdown)}),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([]),
    )
    answer = asyncio.run(pipeline.answer("查询公开背景信息"))
    assert answer.terminal_reason == "EVIDENCE_INSUFFICIENT"
    assert "暂未找到" not in answer.markdown
    assert "教务处公告" in answer.markdown  # 2026-09-05 体验放宽：来源列出（title 而非 URL）
    assert len(answer.sources) == 1
    assert answer.sources[0]["level"] == "general"
    assert any("部分搜索引擎" in item for item in answer.limitations)


def test_private_redirect_target_is_discarded(tmp_path) -> None:
    url = "https://example.com/article"
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        FakeSearch([SearchHit("重定向", url)]),
        FakeCrawler({url: _page(url, "公开页面正文足够长。", final_url="http://127.0.0.1/admin")}),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([]),
    )
    answer = asyncio.run(pipeline.answer("查询公开重定向信息"))
    assert answer.terminal_reason == "EVIDENCE_INSUFFICIENT"
    assert answer.sources == []
    assert any("重定向" in item for item in answer.limitations)


def test_sensitive_query_never_reaches_search(tmp_path) -> None:
    search = FakeSearch([])
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        search,
        FakeCrawler({}),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([]),
    )
    answer = asyncio.run(pipeline.answer("帮我查我的成绩"))
    assert answer.terminal_reason == "PERSONAL_QUERY"
    assert search.queries == []


def test_year_mismatch_evidence_is_excluded(tmp_path) -> None:
    url = "https://www.teach.ustc.edu.cn/notice/notice-teaching/19339.html"
    markdown = "教务处公告明确说明，秋季学期选课通知发布于教学子栏目。"
    source_id = "s-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        FakeSearch([SearchHit("公告", url)]),
        FakeCrawler({url: _page(url, markdown, published_at="2025-07-01")}),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([ExtractedClaim(
            text="秋季学期选课通知发布于教学子栏目。",
            evidence=(ExtractedEvidence(source_id=source_id, relation="supports", quote=markdown),),
        )]),
        rewriter=ScriptedRewriter([["选课通知 2026"]]),
    )

    answer = asyncio.run(pipeline.answer("请问中国科学技术大学2026年秋季学期本科生选课通知在哪里发布？"))
    assert answer.terminal_reason == "EVIDENCE_INSUFFICIENT"
    assert any("发布年份与问题年份不一致" in item for item in answer.limitations)


def test_matching_year_keeps_claim_confirmed(tmp_path) -> None:
    url = "https://www.teach.ustc.edu.cn/notice/notice-teaching/20425.html"
    markdown = "教务处公告明确说明，秋季学期选课通知发布于教学子栏目。"
    source_id = "s-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        FakeSearch([SearchHit("公告", url)]),
        FakeCrawler({url: _page(url, markdown, published_at="2026-07-16")}),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([ExtractedClaim(
            text="秋季学期选课通知发布于教学子栏目。",
            evidence=(ExtractedEvidence(source_id=source_id, relation="supports", quote=markdown),),
        )]),
        rewriter=ScriptedRewriter([["选课通知 2026"]]),
    )

    answer = asyncio.run(pipeline.answer("请问中国科学技术大学2026年秋季学期本科生选课通知在哪里发布？"))
    assert answer.terminal_reason == "web_evidence_confirmed"
    assert answer.claims[0]["status"] == "confirmed"


def test_year_mismatch_evidence_is_excluded(tmp_path) -> None:
    url = "https://www.teach.ustc.edu.cn/notice/notice-teaching/19339.html"
    markdown = "教务处公告明确说明，秋季学期选课通知发布于教学子栏目。"
    source_id = "s-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        FakeSearch([SearchHit("公告", url)]),
        FakeCrawler({url: _page(url, markdown, published_at="2025-07-01")}),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([ExtractedClaim(
            text="秋季学期选课通知发布于教学子栏目。",
            evidence=(ExtractedEvidence(source_id=source_id, relation="supports", quote=markdown),),
        )]),
        rewriter=ScriptedRewriter([["选课通知 2026"]]),
    )

    answer = asyncio.run(pipeline.answer("请问中国科学技术大学2026年秋季学期本科生选课通知在哪里发布？"))
    assert answer.terminal_reason == "EVIDENCE_INSUFFICIENT"
    assert any("发布年份与问题年份不一致" in item for item in answer.limitations)


def test_matching_year_keeps_claim_confirmed(tmp_path) -> None:
    url = "https://www.teach.ustc.edu.cn/notice/notice-teaching/20425.html"
    markdown = "教务处公告明确说明，秋季学期选课通知发布于教学子栏目。"
    source_id = "s-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        FakeSearch([SearchHit("公告", url)]),
        FakeCrawler({url: _page(url, markdown, published_at="2026-07-16")}),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([ExtractedClaim(
            text="秋季学期选课通知发布于教学子栏目。",
            evidence=(ExtractedEvidence(source_id=source_id, relation="supports", quote=markdown),),
        )]),
        rewriter=ScriptedRewriter([["选课通知 2026"]]),
    )

    answer = asyncio.run(pipeline.answer("请问中国科学技术大学2026年秋季学期本科生选课通知在哪里发布？"))
    assert answer.terminal_reason == "web_evidence_confirmed"
    assert answer.claims[0]["status"] == "confirmed"


def test_hits_are_reranked_semantically_before_crawl(tmp_path, monkeypatch) -> None:
    """搜索命中按语义精排后再抓取（trust 级内按 rerank 相关分取前 3）。"""
    urls = [f"https://example.com/news/{name}.html" for name in ("a", "b", "c", "d")]
    hits = [SearchHit(f"标题{i}-{name}", url) for i, (name, url) in enumerate(zip(("a", "b", "c", "d"), urls))]
    pages = {url: _page(url, f"第 {name} 篇文章正文，与前文无关。") for name, url in zip(("a", "b", "c", "d"), urls)}
    calls: dict = {}

    def fake_rerank(query: str, docs: list[str], top_k: int) -> list[int]:
        calls["query"] = query
        calls["docs"] = list(docs)
        assert len(docs) == 4
        return list(range(top_k - 1, -1, -1))  # 倒序：原第 4 条最相关

    monkeypatch.setattr("knowledge.reranker.rerank", fake_rerank)
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        FakeSearch(hits),
        FakeCrawler(pages),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([]),
        rewriter=ScriptedRewriter([["关键词A"]]),
    )

    asyncio.run(pipeline.answer("2026年秋季学期开学时间是几月几号？"))
    # 倒序重排后 top3 = 原 [d, c, b]（原 a 被语义精排挤出抓取预算）
    assert calls["docs"] == [f"标题{i}-{name}\n{hit.snippet}" for i, (name, hit) in enumerate(zip(("a", "b", "c", "d"), hits))]
    assert pipeline.crawler.crawled[:3] == [urls[3], urls[2], urls[1]]


def test_hits_retain_original_order_when_rerank_unavailable(tmp_path) -> None:
    """语义精排不可用时回退原序（trust 级内按 URL 顺序），不影响现有行为。"""
    urls = [f"https://example.com/news/{name}.html" for name in ("a", "b", "c", "d")]
    hits = [SearchHit(f"标题{i}", url) for i, url in enumerate(urls)]
    pages = {url: _page(url, f"第 {name} 篇文章正文。") for name, url in zip(("a", "b", "c", "d"), urls)}
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        FakeSearch(hits),
        FakeCrawler(pages),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([]),
        rewriter=ScriptedRewriter([["关键词A"]]),
    )

    asyncio.run(pipeline.answer("2026年秋季学期开学时间是几月几号？"))
    assert pipeline.crawler.crawled[:3] == urls[:3]


def test_rounds_limit_stops_after_first_round(tmp_path) -> None:
    """rounds_limit=1：第一轮未确认即收束，不再搜索加轮候选。"""
    url = "https://www.teach.ustc.edu.cn/notice/notice-teaching/20425.html"
    markdown = "教务处公告说明，选课通知已发布于教务处教学子栏目。"
    source_id = "s-" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    site_query = "site:ustc.edu.cn 2026 选课"
    search = QueryAwareSearch({site_query: [SearchHit("公告", url)]})
    pipeline = EvidencePipeline(
        make_settings(tmp_path),
        search,
        FakeCrawler({url: _page(url, markdown)}),
        url_guard=UrlGuard(lambda _host, _port: ["8.8.8.8"]),
        extractor=FixedExtractor([]),  # 第一轮永远提取不出 → 不足
        rewriter=ScriptedRewriter([["关键词A"]]),
    )

    answer = asyncio.run(pipeline.answer(
        "请问中国科学技术大学2026年秋季学期本科生选课通知在哪里发布？",
        rounds_limit=1,
    ))
    # 只有 关键词A（+空结果退避重试一次=2 次调用）；不再搜 site 加轮词
    assert search.queries == ["关键词A", "关键词A"]
    assert answer.terminal_reason == "EVIDENCE_INSUFFICIENT"


def test_insufficient_lists_sources_when_extraction_empty() -> None:
    """体验放宽：无提取声明但有来源时，正文列出检索到的内容而非仅有兜底文案。"""
    answer = EvidencePipeline._insufficient(
        [{"source_id": "s1", "title": "中国科大新闻网", "citation": 1}],
        ["部分候选页面未通过抓取或重定向后的安全校验。"],
        claims=[],
    )
    assert "暂未找到" not in answer.markdown
    assert "中国科大新闻网" in answer.markdown
    assert "仅供参考" in answer.markdown


def test_retrieve_keeps_public_web_and_filters_junk(tmp_path):
    urls = [
        "https://zhuanlan.zhihu.com/p/123", "https://github.com/python/cpython",
        "https://docs.python.org/3/library/", "https://devcenter.heroku.com/articles/python",
        "https://www.docin.com/p/1",
        "https://www.2265.com/game/", "https://example.com/bets",
    ]
    hits = [SearchHit("开奖走势图" if url == urls[-1] else "Python 参考资料", url,
                      "部署指南摘要" if url == urls[3] else "") for url in urls]
    crawler = FakeCrawler({url: _page(url, "Python 公开参考资料正文。") for url in urls[:3]})
    pipeline = EvidencePipeline(make_settings(tmp_path), FakeSearch(hits), crawler, extractor=None,
                                url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    result = asyncio.run(pipeline.retrieve("Python 标准库"))
    assert set(crawler.crawled) == set(urls[:4])
    sources = result["sources"]
    assert [s["display_url"] for s in sources] == urls[:4]
    assert [s["institution"] for s in sources] == ["zhihu.com", "github.com", "python.org", "heroku.com"]
    assert all(s["level"] == "third_party" and s["tags"] == ["web", "third_party"] for s in sources)
    assert [s["excerpt_kind"] for s in sources] == ["web_page"] * 3 + ["search_snippet"]
    assert result["outcome"] == "ok" and "本次未取得本校官方来源。" not in result["limitations"]


def test_retrieve_spends_html_slots_in_trust_order_and_skips_wechat(tmp_path):
    wx = ["https://mp.weixin.qq.com/s/example", "https://weixin.qq.com/article", "https://mp.weixin.qq.com/s/more"]
    github = "https://github.com/ustc/guide"
    docs = "https://docs.python.org/3/"
    news = "https://www.news.cn/report"
    campus = "http://department.ustc.edu.cn/guide"
    final = campus.replace("http:", "https:")
    hits = [SearchHit("经验分享", url, "微信搜索摘要" if i != 1 else "") for i, url in enumerate(wx)]
    hits.extend([SearchHit("攻略", github), SearchHit("文档", docs), SearchHit("报道", news),
                 SearchHit("指南", campus, "校内短摘要")])
    crawler = FakeCrawler({url: _page(url, "公开报道或指南正文。") for url in (github, news)})
    crawler.pages[campus] = _page(campus, "科大公开指南正文。", final_url=final)
    pipeline = EvidencePipeline(make_settings(tmp_path), FakeSearch(hits), crawler, extractor=None,
                                url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))

    result = asyncio.run(pipeline.retrieve("科大办事指南"))
    assert sorted(crawler.crawled) == sorted([campus, news, github, docs])
    sources = result["sources"]
    assert [s["display_url"] for s in sources] == [final, news, github, docs, *wx]
    assert [s["level"] for s in sources[:4]] == [
        "official_primary", "reliable_independent", "third_party", "third_party",
    ]
    assert sources[0]["excerpt"] == "科大公开指南正文。" and sources[0]["excerpt_kind"] == "web_page"
    assert [s["excerpt_kind"] for s in sources[4:]] == ["search_snippet", "link_only", "search_snippet"]
    assert sources[4]["excerpt"] == sources[6]["excerpt"] == "微信搜索摘要"
    assert all(s["level"] == "unverified" and "wechat_unverified" in s["tags"] for s in sources[4:])
    assert [s["citation"] for s in sources] == list(range(1, 8))
    assert "本次未取得本校官方来源。" not in result["limitations"]


def test_retrieve_keeps_snippets_on_fetch_error_timeout_or_filtered_body(tmp_path, monkeypatch):
    base = "https://www.ustc.edu.cn"
    hits = [SearchHit("公开事项", base + path, "已有公开摘要" + path) for path in ("/error", "/timeout", "/filtered")]
    crawler = FakeCrawler({})

    async def crawl(url):
        crawler.crawled.append(url)
        if url.endswith("/timeout"):
            await asyncio.Future()
        if url.endswith("/error"):
            raise httpx.ReadError("connection closed")
        return _page(url, "公开页包含手机号 13900000000")

    monkeypatch.setattr(crawler, "crawl", crawl)
    pipeline = EvidencePipeline(make_settings(tmp_path), FakeSearch(hits), crawler, extractor=None,
                                url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    monkeypatch.setattr(pipeline, "_fetch_timeout", lambda: 0.2)
    result = asyncio.run(pipeline.retrieve("科大公开通知"))
    assert sorted(crawler.crawled) == sorted(hit.url for hit in hits)
    assert [(s["excerpt_kind"], s["excerpt"]) for s in result["sources"]] == [
        ("search_snippet", hit.snippet) for hit in hits
    ]
    assert result["outcome"] == "ok"


def test_retrieve_skips_wechat_even_with_unused_html_slots(tmp_path):
    hits = [SearchHit("微信文章", "https://weixin.qq.com/article"),
            SearchHit("微信文章", "https://mp.weixin.qq.com/s/example", "微信搜索摘要")]
    crawler = FakeCrawler({})
    pipeline = EvidencePipeline(make_settings(tmp_path), FakeSearch(hits), crawler, extractor=None,
                                url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    sources = asyncio.run(pipeline.retrieve("微信文章"))["sources"]
    assert crawler.crawled == []
    assert [s["excerpt_kind"] for s in sources] == ["link_only", "search_snippet"]
    assert sources[1]["excerpt"] == "微信搜索摘要"


def test_retrieve_merged_https_upgrade_keeps_page_and_one_citation(tmp_path):
    url = "http://cs.ustc.edu.cn/notice"
    final = "https://cs.ustc.edu.cn/notice"
    hits = [SearchHit("通知", final, "简短摘要"), SearchHit("通知", url)]
    crawler = FakeCrawler({url: _page(url, "学院公开通知正文。", final_url=final)})
    pipeline = EvidencePipeline(make_settings(tmp_path), FakeSearch(hits), crawler, extractor=None,
                                url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    source, = asyncio.run(pipeline.retrieve("科大通知"))["sources"]
    assert source["display_url"] == final and source["citation"] == 1
    assert source["excerpt"] == "学院公开通知正文。" and source["excerpt_kind"] == "web_page"


def test_retrieve_filters_private_third_party_links_even_with_snippets(tmp_path):
    urls = ["http://127.0.0.1/report", "https://intranet.example/report", "http://printer.local/report",
            "https://user:pass@example.com/report", "https://example.com/report?token=private",
            "https://github.com/example/guide"]
    hits = [SearchHit("办事指南", url, "搜索摘要") for url in urls]
    crawler = FakeCrawler({})
    pipeline = EvidencePipeline(make_settings(tmp_path), FakeSearch(hits), crawler, extractor=None,
                                url_guard=UrlGuard(lambda host, _: ["10.0.0.1" if host == "intranet.example" else "8.8.8.8"]))
    result = asyncio.run(pipeline.retrieve("科大办事指南"))
    assert crawler.crawled == [urls[-1]]
    assert [s["display_url"] for s in result["sources"]] == [urls[-1]]
    assert "本次未取得本校官方来源。" in result["limitations"]


def _pdf_pipeline(tmp_path, urls, pages=None, resolved_ip="8.8.8.8"):
    return EvidencePipeline(
        make_settings(tmp_path),
        FakeSearch([SearchHit("公开通知", url) for url in urls]),
        FakeCrawler(pages or {}),
        extractor=FixedExtractor([]),
        url_guard=UrlGuard(lambda *_: [resolved_ip]),
    )


@pytest.mark.parametrize(("host", "redirect_robots"), [
    ("www.teach.ustc.edu.cn", False), ("www.teach.ustc.edu.cn", True),
    ("unlisted.ustc.edu.cn", False),
])
def test_retrieve_official_pdf_reads_pages_beyond_eight_from_guarded_ip(tmp_path, monkeypatch, host, redirect_robots):
    url = f"https://{host}/notice/attachment.PDF?edition=1"
    with pymupdf.open() as document:
        for number in range(1, 10):
            document.new_page().insert_text((50, 50), f"Official notice, page {number}.")
        data = document.tobytes()
    requests = []

    async def download(_transport, request):
        requests.append(request)
        if redirect_robots and request.url.path == "/robots.txt":
            return httpx.Response(302, headers={"Location": "/crawl-rules"})
        if request.url.path in {"/robots.txt", "/crawl-rules"}:
            return httpx.Response(200, text="User-agent: XiaowaAssistant\nAllow: /notice/\nDisallow: /",
                                  headers={"Set-Cookie": "session=discard; Path=/"})
        return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=data)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", download)
    pipeline = _pdf_pipeline(tmp_path, [url])
    result = asyncio.run(pipeline.retrieve("科大通知"))
    expected = ["/robots.txt", "/crawl-rules"] if redirect_robots else ["/robots.txt"]
    assert [r.url.path for r in requests] == [*expected, "/notice/attachment.PDF"]
    assert requests[-1].url == httpx.URL(url).copy_with(host="8.8.8.8")
    assert all(r.url.host == "8.8.8.8" and r.headers["host"] == r.extensions["sni_hostname"]
               == host for r in requests)
    assert {r.headers["user-agent"] for r in requests} == {"XiaowaAssistant/1.0"}
    assert all("cookie" not in r.headers for r in requests)
    assert pipeline.crawler.crawled == []
    source, = result["sources"]
    assert result["outcome"] == "ok"
    assert source["level"] == "official_primary"
    assert source["display_url"] == url and source["excerpt_kind"] == "web_page"
    assert source["excerpt"] == "\n".join(f"Official notice, page {i}." for i in range(1, 10))


@pytest.mark.parametrize(("url", "resolved_ip"), [
    ("https://www.moe.gov.cn/notice.pdf", "8.8.8.8"),
    ("https://www.ustc.edu.cn/notice.pdf", "127.0.0.1"),
    ("https://www.ustc.edu.cn/notice.docx", "8.8.8.8"),
])
def test_retrieve_unapproved_attachment_stays_link_only(tmp_path, monkeypatch, url, resolved_ip):
    async def forbidden(*_):
        pytest.fail("unapproved attachment reached the network")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", forbidden)
    pipeline = _pdf_pipeline(tmp_path, [url], resolved_ip=resolved_ip)
    result = asyncio.run(pipeline.retrieve("科大通知"))
    assert pipeline.crawler.crawled == []
    source, = result["sources"]
    assert source["display_url"] == url and source["excerpt_kind"] == "link_only"
    assert "excerpt" not in source and any("仅标题" in note for note in result["limitations"])


def test_retrieve_pdf_budget_counts_only_approved_downloads(tmp_path, monkeypatch):
    urls = [f"https://{host}/notice.pdf" for host in (
        "unreviewed.ustc.edu.cn", "unlisted.ustc.edu.cn",
        "teach.ustc.edu.cn", "www.ustc.edu.cn", "grad.ustc.edu.cn",
    )]
    urls.insert(0, "https://www.ustc.edu.cn/blocked.pdf")
    requests = []

    async def download(_transport, request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /blocked.pdf")
        assert request.url.path == "/notice.pdf"
        requests.append(request.headers["host"])
        return httpx.Response(404)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", download)
    pipeline = _pdf_pipeline(tmp_path, urls)
    result = asyncio.run(pipeline.retrieve("科大通知"))
    assert requests == ["unreviewed.ustc.edu.cn", "unlisted.ustc.edu.cn", "teach.ustc.edu.cn"]
    assert len(result["sources"]) == 6 and pipeline.crawler.crawled == []


@pytest.mark.parametrize(("status", "headers", "data", "reaches_parser"), [
    (200, {"Content-Length": "10000001"}, b"%PDF-small", False),
    (200, {}, b"%PDF-" + bytes(10_000_000), False),
    (200, {"Content-Type": "text/html"}, b"%PDF-invalid", False),
    (200, {}, b"this is not a PDF", False),
    (200, {}, b"%PDF-broken", True),
    (302, {"Location": "https://other.example/redirect.pdf"}, b"", False),
], ids=["declared-oversize", "streamed-oversize", "mime", "magic", "broken-pdf", "redirect"])
def test_retrieve_rejected_pdf_keeps_html_budget(tmp_path, monkeypatch, status, headers, data, reaches_parser):
    pdf = "https://www.ustc.edu.cn/notice/attachment.pdf"
    html = [f"https://www.ustc.edu.cn/notice/{index}.html" for index in range(3)]
    requests = []
    parsed = []
    open_pdf = pymupdf.open

    def record_parse(**kwargs):
        parsed.append(True)
        return open_pdf(**kwargs)

    async def download(_transport, request):
        if request.url.path == "/robots.txt":
            return httpx.Response(410)
        requests.append(request)
        return httpx.Response(status, headers={"Content-Type": "application/pdf", **headers},
                              stream=httpx.ByteStream(data))

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", download)
    monkeypatch.setattr(pymupdf, "open", record_parse)
    pipeline = _pdf_pipeline(tmp_path, [pdf, *html], {url: _page(url, "公开通知正文。") for url in html})
    result = asyncio.run(pipeline.retrieve("科大通知"))
    source, *html_sources = result["sources"]
    assert len(requests) == 1 and sorted(pipeline.crawler.crawled) == html
    assert bool(parsed) == reaches_parser
    assert source["excerpt_kind"] == "link_only" and "excerpt" not in source
    assert all(item["excerpt_kind"] == "web_page" for item in html_sources)
    assert result["outcome"] == "partial" and any("仅标题" in note for note in result["limitations"])


@pytest.mark.parametrize(("status", "headers", "body"), [
    (200, {}, b"User-agent: XiaowaAssistant\nDisallow: /*.pdf$"),
    (200, {}, b"#" * 65_537),
    (200, {}, b"<html>upstream error</html>"),
    (200, {}, b"\xff"),
    (503, {}, b""),
    (302, {"Location": "https://other.ustc.edu.cn/robots.txt"}, b""),
], ids=["denied", "oversize", "html", "invalid-utf8", "unavailable", "cross-origin"])
def test_retrieve_pdf_requires_robots_permission(tmp_path, monkeypatch, status, headers, body):
    url = "https://www.ustc.edu.cn/notice.pdf"
    requests = []

    async def download(_transport, request):
        requests.append(request.url.path)
        return httpx.Response(status, headers={"Content-Type": "text/plain", **headers}, content=body)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", download)
    result = asyncio.run(_pdf_pipeline(tmp_path, [url]).retrieve("科大通知"))
    assert requests == ["/robots.txt"]
    source, = result["sources"]
    assert result["outcome"] == "partial"
    assert source["display_url"] == url and source["excerpt_kind"] == "link_only" and "excerpt" not in source


@pytest.mark.parametrize("stage", ["search", "robots", "pdf"])
def test_retrieve_propagates_qa_cancelled(tmp_path, monkeypatch, stage):
    pipeline = _pdf_pipeline(tmp_path, ["https://www.ustc.edu.cn/notice.pdf"])

    async def cancelled(*args, **kwargs):
        raise QaCancelled()

    if stage == "search":
        monkeypatch.setattr(pipeline.search, "search", cancelled)
    else:
        async def download(_transport, request):
            if stage == "pdf" and request.url.path == "/robots.txt":
                return httpx.Response(404)
            raise QaCancelled()

        monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", download)
    with pytest.raises(QaCancelled):
        asyncio.run(pipeline.retrieve("科大通知"))


def test_html_pool_backfills_failed_and_filtered_pages_and_caps_attempts(tmp_path):
    urls = [f"https://www.ustc.edu.cn/page{i}" for i in range(11)]
    long_snippet = "公开摘要。" * 900
    hits = [SearchHit("公开通知", url, long_snippet) for url in urls]
    available = {url: _page(url, "公开通知正文。") for url in urls[4:]}
    available[urls[0]] = _page(urls[0], "")
    available[urls[1]] = _page(urls[1], "本页含有手机号 13900000000")
    available[urls[2]] = replace(_page(urls[2], "not HTML"), content_type="application/pdf")
    available[urls[7]] = replace(available[urls[7]], truncated=True)
    crawler = FakeCrawler(available)
    pipeline = EvidencePipeline(make_settings(tmp_path), FakeSearch(hits), crawler, extractor=None,
                                url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    result = asyncio.run(pipeline.retrieve("公开通知"))
    sources = result["sources"]
    assert len(sources) == 10 and set(crawler.crawled) == set(urls[:8])
    assert [s["display_url"] for s in sources if s["excerpt_kind"] == "web_page"] == urls[4:8]
    assert sources[0]["excerpt"] == long_snippet[:4000]
    assert sources[0]["excerpt_truncated"] and sources[7]["excerpt_truncated"]
    assert any("大型网页" in note for note in result["limitations"])

    crawler.pages = {}
    crawler.crawled.clear()
    result = asyncio.run(pipeline.retrieve("公开通知"))
    assert len(crawler.crawled) == 8 and all(s["excerpt_kind"] == "search_snippet" for s in result["sources"])


def test_html_pool_backfills_slow_first_wave_within_shared_deadline(tmp_path, monkeypatch):
    urls = [f"https://www.ustc.edu.cn/page{i}" for i in range(8)]
    crawler = FakeCrawler({})
    in_flight = peak = 0

    async def crawl(url):
        nonlocal in_flight, peak
        crawler.crawled.append(url)
        in_flight += 1
        peak = max(peak, in_flight)
        try:
            if url in urls[:4]:
                await asyncio.Future()
            return _page(url, "来自后续候选的通知正文。")
        finally:
            in_flight -= 1

    monkeypatch.setattr(crawler, "crawl", crawl)
    pipeline = EvidencePipeline(make_settings(tmp_path), FakeSearch([SearchHit("通知", url) for url in urls]),
                                crawler, extractor=None, url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    monkeypatch.setattr(pipeline, "_fetch_timeout", lambda: 0.4)
    result = asyncio.run(asyncio.wait_for(pipeline.retrieve("公开通知"), timeout=0.8))
    assert len(crawler.crawled) == 8 and 0 < peak <= 4 and in_flight == 0
    assert [s["display_url"] for s in result["sources"] if s["excerpt_kind"] == "web_page"] == urls[4:]


def test_retrieve_pdf_selects_late_record_and_headers_even_with_snippet(tmp_path, monkeypatch):
    url = "https://www.ustc.edu.cn/notice.pdf"
    with pymupdf.open() as document:
        for i in range(1, 17):
            page = document.new_page()
            page.insert_text((35, 30), "Official register of proposed projects" if i == 1 else f"Page {i}")
            if i == 14:
                page.insert_text((35, 52), "Project number   Project title   Advisor")
            for row in range(38):
                text = "A-144   Deep sky survey   Mentor Lin" if (i, row) == (14, 32) else (
                    f"A-{i:02d}-{row:02d}   Routine project   Another mentor")
                page.insert_text((35, 68 + row * 16), text)
        data = document.tobytes()

    async def download(_transport, request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=data)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", download)
    pipeline = _pdf_pipeline(tmp_path, [url])
    pipeline.search = FakeSearch([SearchHit("公开公示名单", url, "简短的检索摘要")])
    result = asyncio.run(pipeline.retrieve("Deep sky survey Mentor Lin"))
    source, = result["sources"]
    assert source["excerpt_kind"] == "web_page" and source["excerpt_truncated"]
    assert len(source["excerpt"]) <= 10_000
    lines = source["excerpt"].splitlines()
    assert "Official register of proposed projects" in "\n".join(lines[:2])
    target_index = next(i for i, line in enumerate(lines) if "A-144" in line)
    assert next(line for line in reversed(lines[:target_index]) if line.startswith("〔PDF 文件第")) == "〔PDF 文件第 14 页〕"
    assert any("Project number" in line and "Advisor" in line for line in lines)
    assert any("A-144" in line and "Mentor Lin" in line for line in lines)


def test_pdf_cap_and_privacy_cover_the_full_scanned_text(monkeypatch):
    from xiaowo_web.evidence import pipeline as module

    with pymupdf.open() as doc:
        for i in range(1, 81):
            doc.new_page().insert_text((35, 30), f"Public notice from page {i}.")
        data = bytearray(doc.tobytes())
        excerpt = module._pdf_excerpt(data, query="public")
        assert "Public notice from page 80." in excerpt["excerpt"]
        assert excerpt["excerpt_truncated"] is False
        doc[79].insert_text((35, 50), "token=unpublished-test-value")
        assert module._pdf_excerpt(bytearray(doc.tobytes()), query="page 2") == {}
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        page = doc.new_page()
        assert module._pdf_excerpt(bytearray(doc.tobytes()), query="page 2") == {}
        page.insert_text((35, 30), "token=unpublished-test-value")
        assert module._pdf_excerpt(bytearray(doc.tobytes()), query="page 2") == {}
    monkeypatch.setattr(module, "_PDF_TEXT_LIMIT", 512)
    assert module._pdf_excerpt(data, query="page 2") == {}


def test_pdf_and_html_share_request_attempt_ceiling(tmp_path, monkeypatch):
    pdfs = [f"https://www.ustc.edu.cn/p{i}.pdf" for i in range(3)]
    pages = [f"https://www.ustc.edu.cn/page{i}" for i in range(7)]
    requests = []

    async def download(_transport, request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        requests.append(request.url.path)
        return httpx.Response(404)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", download)
    pipeline = _pdf_pipeline(tmp_path, [*pdfs, *pages])
    result = asyncio.run(pipeline.retrieve("公开指南"))
    assert 1 <= len(requests) <= 3
    assert len(pipeline.crawler.crawled) + len(requests) == 8
    assert len(result["sources"]) == 10


def test_official_pdf_accepts_ten_megabyte_identity_response(tmp_path, monkeypatch):
    url = "https://www.ustc.edu.cn/notice.pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((35, 30), "Public register with appendix.")
        prefix, suffix = doc.tobytes().rsplit(b"startxref", 1)
    padding = b" " * (10_000_000 - len(prefix) - len(b"startxref") - len(suffix))
    data = prefix + padding + b"startxref" + suffix

    async def download(_transport, request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=data)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", download)
    result = asyncio.run(_pdf_pipeline(tmp_path, [url]).retrieve("public register"))
    assert result["sources"][0]["excerpt"] == "Public register with appendix."


def test_partial_html_only_supplies_readable_evidence(tmp_path):
    url = "https://www.teach.ustc.edu.cn/notice/1"
    body = "教务处公开说明，本事项自二零二六年九月一日起执行。" * 20
    source_id = "s-" + hashlib.sha256(url.encode()).hexdigest()[:12]
    pipeline = EvidencePipeline(
        make_settings(tmp_path), FakeSearch([SearchHit("公告", url)]),
        FakeCrawler({url: replace(_page(url, body), truncated=True)}),
        url_guard=UrlGuard(lambda *_: ["8.8.8.8"]),
        extractor=FixedExtractor([ExtractedClaim(text="本事项自九月一日起执行。", evidence=(
            ExtractedEvidence(source_id=source_id, relation="supports", quote=body[:28]),
        ))]),
    )
    partial, = asyncio.run(pipeline.retrieve("公开事项"))["sources"]
    assert partial["excerpt"] == body and partial["excerpt_truncated"]
    result = asyncio.run(pipeline.answer("公开事项何时执行"))
    assert not result.ingestion_candidates
    assert all(claim["status"] != "confirmed" for claim in result.claims)
    candidates = asyncio.run(pipeline.fetch_candidates_for_ingestion(
        [url], snippets={url: {"title": "搜索摘要", "content": body}}))
    assert candidates == []


def test_search_and_page_titles_checked_before_display_cutoff(tmp_path):
    urls = ["https://www.ustc.edu.cn/page", "https://www.ustc.edu.cn/snippet"]
    unsafe_title = "公开标题" * 35 + "token=private-value"
    pipeline = EvidencePipeline(
        make_settings(tmp_path), FakeSearch([SearchHit(unsafe_title, url, "公开摘要") for url in urls]),
        FakeCrawler({urls[0]: replace(_page(urls[0], "公开正文"), title=unsafe_title)}),
        url_guard=UrlGuard(lambda *_: ["8.8.8.8"]), extractor=None,
    )
    sources = asyncio.run(pipeline.retrieve("公开标题"))["sources"]
    assert [s["title"] for s in sources] == ["www.ustc.edu.cn"] * 2
    assert [s["excerpt_kind"] for s in sources] == ["web_page", "search_snippet"]


def test_dns_rejection_never_turns_private_pdf_into_snippet_evidence(tmp_path):
    url = "https://www.ustc.edu.cn/private.pdf"
    pipeline = _pdf_pipeline(tmp_path, [url], resolved_ip="127.0.0.1")
    pipeline.search = FakeSearch([SearchHit("附件", url, "不可作为公开来源的声明")])
    source, = asyncio.run(pipeline.retrieve("公开附件"))["sources"]
    assert source["excerpt_kind"] == "link_only" and "excerpt" not in source


def test_dns_unavailable_keeps_official_search_result_but_blocks_unverified_domain(tmp_path):
    urls = ["https://www.ustc.edu.cn/page", "https://example.org/page"]
    search = FakeSearch([SearchHit("公开通知", url, "公开搜索摘要") for url in urls])
    crawler = FakeCrawler({})
    pipeline = EvidencePipeline(make_settings(tmp_path), search, crawler, extractor=None,
                                url_guard=UrlGuard(lambda *_: []))
    source, = asyncio.run(pipeline.retrieve("公开通知"))["sources"]
    assert source["display_url"] == urls[0] and source["excerpt_kind"] == "search_snippet"
    assert not crawler.crawled


@pytest.mark.parametrize("fragment", [
    "<td>项目名称</td><td>项目<br>...<td>所属重点领域</td><td>项目类型</td>"
    "<td>项目<br>期限</td><td>项目负责人<br>...</tr>...<td>S202610358064</td>"
    "<td>面向智慧物流的主从协同式无源监测系统设计</td><td>省级</td>...<td>曹晨红</td></tr>",
    "| 项目名称 | 项目负责人 | …… | 指导教师 |\n…\n| S202610358064 | 省级 | … | 曹晨红 |",
    "&lt;td&gt;项目负责人&lt;/td&gt;…&lt;td&gt;曹晨红&lt;/td&gt;",
])
def test_elided_table_search_hit_is_link_only_until_original_is_read(tmp_path, fragment):
    encoded_url = "https://www.ustc.edu.cn/docs/%E7%AB%8B%E9%A1%B9%E5%85%AC%E7%A4%BA.html"
    fake = FakeCrawler({})
    title = "<table><tr><td>序号</td><td>立项年份</td><td>项目负责人</td><td>项"
    pipe = EvidencePipeline(make_settings(tmp_path), FakeSearch([SearchHit(title, encoded_url, fragment)]),
                            fake, extractor=None, url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    result = asyncio.run(pipe.retrieve("项目公示"))
    source, = result["sources"]
    assert source["excerpt_kind"] == "link_only" and "excerpt" not in source
    assert source["title"] == "立项公示.html"
    assert any("表格" in note and "角色" in note for note in result["limitations"])
    fake.pages[encoded_url] = _page(encoded_url, "| 项目名称 | 指导教师 |\n| --- | --- |\n| 项目甲 | 公开教师 |")
    complete = asyncio.run(pipe.retrieve("项目公示"))
    source, = complete["sources"]
    assert source["excerpt_kind"] == "web_page" and "指导教师" in source["excerpt"]
    assert all("角色" not in note for note in complete["limitations"])


@pytest.mark.parametrize("snippet", [
    "公开研究资料……后续进展如下。" * 300,
    "| 项目名称 | 指导教师 |\n| --- | --- |\n| 项目甲 | 曹晨红 |",
    "<table><tr><th>项目名称</th><th>指导教师</th></tr><tr><td>省略号……的用法</td><td>曹晨红</td></tr></table>",
    "| 记号 | 说明 |\n| --- | --- |\n| ... | 省略号写法 |",
])
def test_search_preserves_prose_and_aligned_tables(tmp_path, snippet):
    url = "https://www.ustc.edu.cn/material"
    pipe = EvidencePipeline(make_settings(tmp_path), FakeSearch([SearchHit("公开材料", url, snippet)]),
                            FakeCrawler({}), extractor=None, url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    result = asyncio.run(pipe.retrieve("公开材料"))
    source, = result["sources"]
    assert source["excerpt_kind"] == "search_snippet" and source["excerpt"] == snippet[:4000]


def test_crawl_network_timeout_leaves_completed_page_time_for_excerpt(tmp_path, monkeypatch):
    import time
    urls = [f"https://www.ustc.edu.cn/page{i}" for i in range(5)]
    crawler = FakeCrawler({})
    async def crawl(url):
        crawler.crawled.append(url)
        await asyncio.sleep(0.30)
        return _page(url, "已取回的完整正文")
    monkeypatch.setattr(crawler, "crawl", crawl)
    pipe = EvidencePipeline(make_settings(tmp_path), FakeSearch([SearchHit("公开", url) for url in urls]),
                            crawler, extractor=None, url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    original = pipe._public_source
    def select(*args):
        time.sleep(0.28)
        return original(*args)
    monkeypatch.setattr(pipe, "_public_source", select)
    monkeypatch.setattr(pipe, "_fetch_timeout", lambda: 1.0)
    result = asyncio.run(pipe.retrieve("公开文档"))
    assert [s["excerpt_kind"] for s in result["sources"]].count("web_page") == 4
    assert set(crawler.crawled) == set(urls[:4])


@pytest.mark.parametrize("search_down", [False, True])
def test_explicit_official_url_needs_verified_body_and_comes_first(tmp_path, search_down):
    url = "https://www.teach.ustc.edu.cn/notice/official.html"
    other = "https://www.ustc.edu.cn/announcements"
    class Search(FakeSearch):
        async def search(self, query, *, limit):
            assert "http" not in query and "/notice/" not in query and "目标行" in query
            if search_down:
                raise httpx.ReadTimeout("search timed out")
            return await super().search(query, limit=limit)
    crawler = FakeCrawler({url: _page(url,"校方公开的目标行。"), other: _page(other,"另一公开来源。")})
    pipeline = EvidencePipeline(make_settings(tmp_path), Search([SearchHit("其他来源", other)]), crawler,
                                extractor=None, url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    result = asyncio.run(pipeline.retrieve(f"目标行 {url}", requested_url=url))
    assert [(s["display_url"], s["excerpt_kind"]) for s in result["sources"]] == [
        (u,"web_page") for u in ([url] if search_down else [url,other])]
    assert result["sources"][0]["citation"] == 1
    crawler.pages.pop(url)
    rejected = asyncio.run(pipeline.retrieve(f"目标行 {url}", requested_url=url))
    assert all(s["display_url"] != url for s in rejected["sources"])


@pytest.mark.parametrize(("url","ip"), [
    ("https://example.net/page", "8.8.8.8"),
    ("https://www.ustc.edu.cn.example.net/page", "8.8.8.8"),
    ("https://www.ustc.edu.cn/page", "127.0.0.1"),
    ("https://teacher:pwd@www.ustc.edu.cn/page", "8.8.8.8"),
    ("https://www.ustc.edu.cn/page?auth_token=private", "8.8.8.8"),
    ("https://www.ustc.edu.cn/PB25111691/detail", "8.8.8.8"),
    ("https://www.ustc.edu.cn:8080/page", "8.8.8.8"),
    ("https://www.ustc.edu.cn/portal/login", "8.8.8.8"),
])
def test_explicit_private_or_unverified_urls_never_reach_fetch_or_search(tmp_path,url,ip):
    pipeline = _pdf_pipeline(tmp_path, [], resolved_ip=ip)
    result = asyncio.run(pipeline.retrieve("目标行 " + url, requested_url=url))
    assert not result["sources"] and not pipeline.crawler.crawled
    assert all("http" not in q for q in pipeline.search.queries)


def test_requested_campus_pdf_uses_normal_attachment_security_on_empty_search(tmp_path, monkeypatch):
    with pymupdf.open() as doc:
        doc.new_page().insert_text((35,30), "Approved public report.")
        pdf=doc.tobytes()
    url="https://www.teach.ustc.edu.cn/a.pdf"
    requests=[]
    async def fetch(self,req):
        assert req.url.host == "8.8.8.8" and req.extensions["sni_hostname"]=="www.teach.ustc.edu.cn"
        requests.append(req.url.path)
        if req.url.path=="/robots.txt": return httpx.Response(404)
        return httpx.Response(200,headers={"Content-Type":"application/pdf"},content=pdf)
    monkeypatch.setattr(httpx.AsyncHTTPTransport,"handle_async_request",fetch)
    p=_pdf_pipeline(tmp_path,[])
    source,=asyncio.run(p.retrieve("公开报告",requested_url=url))["sources"]
    assert requests==["/robots.txt","/a.pdf"] and source["excerpt"]=="Approved public report."


@pytest.mark.parametrize("explicit", [False, True])
def test_leading_document_can_use_more_than_half_the_fetch_deadline(tmp_path, monkeypatch, explicit):
    urls = [f"https://www.ustc.edu.cn/report{i}" for i in range(6)]
    crawler = FakeCrawler({})
    async def slow_report(url):
        crawler.crawled.append(url)
        if url == urls[0]:
            await asyncio.sleep(.48)
            return _page(url, "目标章节的原文。")
        raise httpx.ReadError("missing candidate")
    monkeypatch.setattr(crawler, "crawl", slow_report)
    hits = [SearchHit("目录", url, "来源摘要") for url in (urls[1:] if explicit else urls)]
    pipe = EvidencePipeline(make_settings(tmp_path), FakeSearch(hits), crawler, extractor=None,
                            url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    monkeypatch.setattr(pipe, "_fetch_timeout", lambda: .8)
    result = asyncio.run(pipe.retrieve("报告章节", requested_url=urls[0] if explicit else None))
    assert result["sources"][0]["excerpt"] == "目标章节的原文。"
    assert result["sources"][0]["display_url"] == urls[0]


def test_explicit_url_only_omits_provider_query_and_requires_safe_content(tmp_path):
    url = "https://www.ustc.edu.cn/documents/report"
    pipe = _pdf_pipeline(tmp_path, [], {url: _page(url, "公开内容后包含手机号 13900000000")})
    result = asyncio.run(pipe.retrieve(url, requested_url=url))
    assert not result["sources"] and not pipe.search.queries
    assert pipe.crawler.crawled == [url]


def test_requested_url_shares_ten_candidate_limit_before_dns(tmp_path):
    hosts = [f"candidate{i}.ustc.edu.cn" for i in range(10)]
    target = "https://explicit.ustc.edu.cn/doc"
    resolved = []

    def resolver(host, _port):
        resolved.append(host)
        return ["8.8.8.8"]

    hits = [SearchHit("公开材料", f"https://{host}/doc", "搜索摘要") for host in hosts]
    pipe = EvidencePipeline(make_settings(tmp_path), FakeSearch(hits),
                            FakeCrawler({target: _page(target, "已核验的指定原文")}), extractor=None,
                            url_guard=UrlGuard(resolver))
    result = asyncio.run(pipe.retrieve("公开材料", requested_url=target))
    assert [source["display_url"] for source in result["sources"]] == [target, *(hit.url for hit in hits[:9])]
    assert set(resolved) == {"explicit.ustc.edu.cn", *hosts[:9]}


def test_requested_url_rejected_after_normalization_keeps_independent_results(tmp_path):
    # A raw Unicode path can fit the input limit while its escaped URL exceeds it.
    target = "https://www.ustc.edu.cn/" + "甲" * 500
    url = "https://www.ustc.edu.cn/notice"
    pipe = _pdf_pipeline(tmp_path, [url], {url: _page(url, "可独立验证的公开通知")})
    result = asyncio.run(pipe.retrieve("公开材料", requested_url=target))
    source, = result["sources"]
    assert source["display_url"] == url and pipe.crawler.crawled == [url]

@pytest.mark.parametrize("end_of_page,start_of_page", [
    ("Public material and token", "=synthetic-test-value"),
    ("Public material PB25", "111691"),
])
def test_pdf_page_labels_cannot_break_cross_page_privacy(end_of_page, start_of_page):
    from xiaowo_web.evidence.pipeline import _pdf_excerpt

    with pymupdf.open() as doc:
        doc.new_page().insert_text((35, 30), end_of_page)
        doc.new_page().insert_text((35, 30), start_of_page)
        assert _pdf_excerpt(bytearray(doc.tobytes()), "Public material") == {}


def test_pdf_file_page_number_counts_blank_pages_and_distinguishes_printed_footer():
    from xiaowo_web.evidence.pipeline import _pdf_excerpt

    with pymupdf.open() as doc:
        doc.new_page()
        page = doc.new_page()
        page.insert_text((35, 30), "Table continues on the following page.")
        page.insert_text((35, 780), "10")
        page = doc.new_page()
        page.insert_text((35, 30), "Metric      Value\nTelescope area     500")
        page.insert_text((35, 780), "11")
        result = _pdf_excerpt(bytearray(doc.tobytes()), "Telescope area")
    assert result["excerpt_truncated"] is False
    target = result["excerpt"].split("Telescope area")[0]
    assert target.rfind("〔PDF 文件第 3 页〕") > target.rfind("10") >= 0


def test_requested_physical_pdf_page_survives_generic_query_and_is_scoped_to_target(tmp_path, monkeypatch):
    urls = ["https://www.teach.ustc.edu.cn/first.pdf", "https://www.teach.ustc.edu.cn/second.pdf"]
    with pymupdf.open() as doc:
        for n in range(1, 19):
            page = doc.new_page()
            page.insert_text((35, 30), f"Public annual quality report section {n}")
            if n == 12:
                page.insert_text((35, 52), "Project number   Project title   Advisor")
            for r in range(38):
                text = "A-144   Hidden target   Mentor Lin" if (n, r) == (13, 33) else (
                    f"Report {n:02d}-{r:02d} describes funding and teaching at the university.")
                page.insert_text((35, 70 + r * 16), text)
        data = doc.tobytes()
        target_page = doc[12].get_text(sort=True).strip()

    async def fetch(_self, request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, headers={"Content-Type": "application/pdf"}, content=data)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", fetch)
    pipeline = _pdf_pipeline(tmp_path, [urls[1]])
    first, other = asyncio.run(pipeline.retrieve(
        "University annual quality report", requested_url=urls[0], requested_page=13))["sources"]
    assert first["display_url"] == urls[0] and len(first["excerpt"]) <= 10_000
    assert f"〔PDF 文件第 13 页〕\n{target_page}" in first["excerpt"]
    assert "Project number" in first["excerpt"] and "Hidden target" not in other["excerpt"]


def test_long_requested_page_uses_in_page_windows_and_scans_other_pages_first():
    from xiaowo_web.evidence.excerpts import public_pdf_excerpt

    filler = "Other public information in this report.\n" * 500
    header = "| Project | Advisor |\n| --- | --- |"
    row = "| Astronomy | Mentor Lin |"
    pages = [filler, header + "\n" + filler + row + "\n" + filler, filler]
    selected = public_pdf_excerpt(pages, query="Astronomy Mentor Lin", requested_page=2, max_chars=10_000)
    assert selected["excerpt_truncated"] and len(selected["excerpt"]) <= 10_000
    assert header in selected["excerpt"] and row in selected["excerpt"]
    assert "〔PDF 文件第 2 页〕" in selected["excerpt"].split(row)[0]
    assert public_pdf_excerpt([*pages, "token=synthetic-private-value"], query="Astronomy",
                              requested_page=2, max_chars=10_000) == {}
    assert public_pdf_excerpt(pages, query="Astronomy", requested_page=9, max_chars=10_000) == {}
    assert public_pdf_excerpt([filler, ""], query="Astronomy", requested_page=2, max_chars=10_000) == {}


@pytest.mark.parametrize("prior_footer,footer_x,expected", [("10", 292, True), ("4", 292, False), ("10", 35, False)])
def test_explicit_pdf_page_uses_verified_printed_footer_and_omits_competing_pages(prior_footer, footer_x, expected):
    from xiaowo_web.evidence.pipeline import _pdf_excerpt

    with pymupdf.open() as doc:
        cover = doc.new_page()
        cover.insert_text((50, 50), "Annual quality report")
        prior = doc.new_page()
        prior.insert_text((50, 50), "Previous-page discussion: gym total 33355.16 and average 0.86.")
        prior.insert_text((292, 780), prior_footer)
        target = doc.new_page()
        target.insert_text((50, 50), "Metric    Total area    Area per student\nGym area    33355.16    0.86")
        target.insert_text((footer_x, 780), "11")
        data = bytearray(doc.tobytes())
    result = _pdf_excerpt(data, query="annual quality report gym area", requested_page=3)
    assert "PDF 文件第 3 页" in result["excerpt"].splitlines()[0]
    assert ("印刷页码 11" in result["excerpt"].splitlines()[0]) is expected
    assert "Previous-page discussion" not in result["excerpt"] and "PDF 文件第 2 页" not in result["excerpt"]
    assert "Gym area" in result["excerpt"] and "Annual quality report" in result["excerpt"]
