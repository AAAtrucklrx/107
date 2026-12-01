import asyncio
import threading
from dataclasses import replace

import pytest

from tests.web.test_legacy_runner import _request
from tests.web.test_evidence_pipeline import FakeSearch, FakeCrawler
from tests.web.helpers import make_settings
from xiaowo_web.chat.runner import LegacyQaRunner
from xiaowo_web.evidence.pipeline import EvidencePipeline
from xiaowo_web.evidence.models import SearchHit


def test_adapter_does_not_eagerly_query_approved_index_or_shortcut_greeting():
    called = []
    class Retriever:
        def search(self, *args):
            pytest.fail("eager approved index")
    def graph(question, **kwargs):
        called.append(question)
        return {"answer": "你好，今天怎么样？", "unified": True}
    runner = LegacyQaRunner(graph, approved_retriever=Retriever())
    try:
        result = asyncio.run(runner.run(replace(_request(), question="你好")))
        assert called == ["你好"] and result.markdown == "你好，今天怎么样？"
    finally:
        runner.close()


def test_unmatched_candidates_are_not_sources():
    runner = LegacyQaRunner(lambda *a, **kw: {"answer": "暂无可靠资料", "candidates_found": False,
        "candidates": [{"id": "off-topic", "content": "错题", "score": .1}]})
    try:
        result = asyncio.run(runner.run(_request()))
        assert result.sources == [] and result.claims[0]["evidence"] == []
    finally:
        runner.close()


def test_same_page_found_by_two_searches_has_one_source_and_citation():
    source = {"source_id": "web-same", "display_url": "https://www.ustc.edu.cn/news/1",
              "title": "官方通知", "level": "official_primary", "excerpt": "公开通知正文"}
    runner = LegacyQaRunner(lambda *a, **kw: {"answer": "公开通知【W1】【W2】", "unified": True,
        "web_sources": [{**source, "citation_marker": "【W1】"}, {**source, "citation_marker": "【W2】"}]})
    try:
        result = asyncio.run(runner.run(_request()))
        assert len(result.sources) == 1 and result.markdown == "公开通知[1]"
    finally:
        runner.close()


def test_campus_notice_and_cited_faq_share_one_source_card():
    url = "https://www.ustc.edu.cn/news/1"
    notice = {"title": "官方通知", "source_url": url, "summary": "通知正文"}
    candidate = {"id": "notice:1", "title": "官方通知", "source": url,
                 "content": "通知正文", "citation_marker": "【K1】"}
    runner = LegacyQaRunner(lambda *a, **kw: {
        "answer": "通知内容【K1】", "unified": True, "candidates_found": True,
        "candidates": [candidate], "tool_results": [{
            "tool": "search_campus_notices", "status": "done",
            "result": {"found": True, "results": [notice]},
        }],
    })
    try:
        result = asyncio.run(runner.run(_request()))
    finally:
        runner.close()
    assert result.markdown == "通知内容[1]"
    assert [source["display_url"] for source in result.sources] == [url]
    assert result.sources[0]["excerpt"] == "通知正文"
    assert all(row["source_id"] == result.sources[0]["source_id"] for row in result.claims[0]["evidence"])


def test_campus_notice_mentioned_by_short_title_survives_source_limit():
    notices = [{"title": f"科研公告{i}", "source_url": f"https://www.ustc.edu.cn/news/{i}"}
               for i in range(9)]
    main_notice = {"title": "关于2026-2027学年大学生研究计划申报的通知",
                   "source_url": "https://www.teach.ustc.edu.cn/notice/notice-teaching/20717.html"}
    other_titles = "、".join(item["title"] for item in notices)
    runner = LegacyQaRunner(lambda *a, **kw: {
        "answer": f"学生可关注**大学生研究计划（URP）申报**。其他还有{other_titles}。", "unified": True,
        "tool_results": [
            {"tool": "search_campus_notices", "status": "done", "result": {"results": notices}},
            {"tool": "search_campus_notices", "status": "done", "result": {"results": [main_notice]}},
        ],
    })
    try:
        result = asyncio.run(runner.run(_request()))
    finally:
        runner.close()
    assert [row["display_url"] for row in result.sources] == [
        main_notice["source_url"], *(item["source_url"] for item in notices[:4])
    ]


def test_campus_faculty_sources_prioritize_names_and_urls_across_tool_calls():
    early = [{"name_zh": f"学者{i}", "faculty_url": f"https://faculty.ustc.edu.cn/{i}"} for i in range(5)]
    url = "https://faculty.ustc.edu.cn/private-example"
    name_only = {"name_zh": "张小明", "faculty_url": "https://faculty.ustc.edu.cn/zhang"}
    url_only = {"name_zh": "李四", "faculty_url": url}
    directory = "https://www.ustc.edu.cn/directory"
    runner = LegacyQaRunner(lambda *a, **kw: {
        "answer": f"**张小明**在信息学院。[另一位导师]({url})，另可查[院系]({directory})。",
        "unified": True,
        "tool_results": [
            {"tool": "query_faculty_and_org", "status": "done", "result": {
                "scholars": early, "org_units": [{"canonical_name": "无关学院", "source_url": directory}],
            }},
            {"tool": "query_faculty_and_org", "status": "done", "result": {
                "scholars": [name_only, url_only],
                "org_units": [{"canonical_name": "信息科学技术学院", "aliases": ["信息学院"],
                               "source_url": directory}],
            }},
        ],
    })
    try:
        result = asyncio.run(runner.run(_request()))
    finally:
        runner.close()
    assert [row["title"] for row in result.sources[:3]] == ["张小明", "信息科学技术学院", "李四"]
    assert len(result.sources) == 5
    assert [row["display_url"] for row in result.sources[:3]] == [name_only["faculty_url"], directory, url]


def test_campus_faculty_sources_keep_mentioned_platform_after_five_scholars():
    from xiaowo_web.chat.runner import _tool_records

    scholars = [
        {"name_zh": f"导师{i}", "faculty_url": f"https://faculty.ustc.edu.cn/mentor{i}"}
        for i in range(1, 7)
    ]
    platform = {
        "canonical_name": "语音及语言信息处理国家工程研究中心",
        "unit_type": "research_center",
        "source_url": "https://nelslip.ustc.edu.cn/",
    }
    other_platform = {
        "canonical_name": "无关研究中心",
        "unit_type": "research_center",
        "source_url": "https://www.ustc.edu.cn/unrelated",
    }
    answer = "、".join(row["name_zh"] for row in scholars) + "。科研平台：" + platform["canonical_name"]
    records = _tool_records([
        {"tool": "query_faculty_and_org", "status": "done", "result": {"scholars": scholars}},
        {"tool": "query_faculty_and_org", "status": "done", "result": {"org_units": [other_platform, platform]}},
    ], answer)
    assert [source["display_url"] for source, _ in records] == [
        *(row["faculty_url"] for row in scholars[:4]), platform["source_url"],
    ]


def test_cancel_await_sets_worker_event():
    started, ended = threading.Event(), threading.Event()
    def graph(question, *, cancel_event, **kwargs):
        started.set()
        assert cancel_event.wait(2), "cancellation did not reach the worker"
        ended.set()
        return {"answer": "迟到结果"}
    runner = LegacyQaRunner(graph)
    async def scenario():
        task = asyncio.create_task(runner.run(_request()))
        assert await asyncio.to_thread(started.wait, 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await asyncio.to_thread(ended.wait, 2)
    try:
        asyncio.run(scenario())
    finally:
        runner.close()


def test_public_search_is_one_retrieval_without_rewriter_or_answer(tmp_path):
    search = FakeSearch([SearchHit("通知", "https://www.ustc.edu.cn/news", "公开摘要")])
    pipeline = EvidencePipeline(make_settings(tmp_path), search, FakeCrawler({}), extractor=None)
    async def forbidden(*args, **kwargs):
        pytest.fail("not part of retrieval tool")
    pipeline.answer = forbidden
    pipeline.rewriter.rewrite = forbidden
    result = asyncio.run(pipeline.retrieve("科大通知"))
    assert result["outcome"] == "ok" and search.queries == ["科大通知"]
    assert result["sources"][0]["excerpt"] == "公开摘要"


def test_node_results_without_snippets_fetch_at_most_three_safe_pages(tmp_path):
    from tests.web.test_evidence_pipeline import _page
    from xiaowo_web.evidence.url_security import UrlGuard
    urls = [f"https://www.ustc.edu.cn/news/{i}" for i in range(5)]
    crawler = FakeCrawler({url: _page(url, "官网正文：这是一条公开校园通知。") for url in urls})
    search = FakeSearch([SearchHit("通知", url) for url in urls])
    pipeline = EvidencePipeline(make_settings(tmp_path), search, crawler, extractor=None,
                                url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    result = asyncio.run(pipeline.retrieve("科大通知"))
    assert len(crawler.crawled) == 3 and search.queries == ["科大通知"]
    assert len(result["sources"]) == 5 and result["outcome"] == "partial"
    assert sum(s["excerpt_kind"] == "web_page" for s in result["sources"]) == 3
    assert all("官网正文" in s["excerpt"] for s in result["sources"] if s.get("excerpt"))


def test_failed_fetch_keeps_real_official_link_without_inventing_content(tmp_path):
    from xiaowo_web.evidence.url_security import UrlGuard
    url = "https://www.ustc.edu.cn/news/1"
    crawler = FakeCrawler({})
    pipeline = EvidencePipeline(make_settings(tmp_path), FakeSearch([SearchHit("官方通知标题", url)]),
                                crawler, extractor=None, url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    result = asyncio.run(pipeline.retrieve("科大通知"))
    assert result["outcome"] == "partial" and len(result["sources"]) == 1
    assert result["sources"][0]["display_url"] == url
    assert result["sources"][0]["excerpt_kind"] == "link_only"
    assert not result["sources"][0].get("excerpt")
    assert any("仅标题" in note for note in result["limitations"])


@pytest.mark.parametrize("private", [True, False])
def test_public_tool_cannot_forward_private_context(tmp_path, private):
    class Pipeline:
        async def retrieve(self, *args, **kwargs):
            pytest.fail("private request must not leave process")
    def graph(question, *, public_search=None, **kwargs):
        assert public_search is None
        return {"answer": "请使用个人查询。"}
    runner = LegacyQaRunner(graph, public_pipeline=Pipeline())
    request = replace(_request(), question="那门课呢" if private else "我的成绩是多少",
                      effective_mode="auto", history_context_private=private)
    try:
        asyncio.run(runner.run(request))
    finally:
        runner.close()


def test_unrelated_public_question_never_exports_old_private_history():
    seen = []
    class Pipeline:
        async def retrieve(self, query):
            seen.append(query)
            return {"outcome": "empty", "sources": []}
    def graph(question, *, public_search=None, **kwargs):
        public_search("合成私人成绩87分的同学 科大通知")
        return {"answer": "未找到。"}
    runner = LegacyQaRunner(graph, public_pipeline=Pipeline())
    request = replace(_request(), question="科大最近公开的通知", effective_mode="auto",
                      chat_history=[{"role": "user", "content": "我的成绩"},
                                    {"role": "assistant", "content": "合成私人成绩87分"}])
    try:
        asyncio.run(runner.run(request))
        assert seen == ["科大最近公开的通知"]
    finally:
        runner.close()
