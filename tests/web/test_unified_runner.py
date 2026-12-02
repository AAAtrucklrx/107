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


def test_web_cards_keep_cited_provenance_when_tools_and_repeated_searches_share_urls():
    notice = {"title": "办事入口", "source_url": "https://www.ustc.edu.cn/notice"}
    page = {"source_id": "web-campus", "title": "开放安排", "display_url": notice["source_url"],
            "citation_marker": "【W1】", "level": "official_primary", "excerpt_kind": "web_page",
            "excerpt": "周一开放。"}
    snippet = {"source_id": "web-guide", "title": "参观攻略", "display_url": "https://example.org/guide",
               "citation_marker": "【W2】", "level": "third_party", "excerpt_kind": "search_snippet",
               "excerpt": "参观前需预约。"}
    link = {**snippet, "citation_marker": "【W3】", "excerpt_kind": "link_only"}
    del link["excerpt"]
    runner = LegacyQaRunner(lambda *a, **kw: {
        "answer": "先预约【W2】【W3】，周一开放【W1】。", "unified": True, "web_sources": [page, snippet, link],
        "tool_results": [{"tool": "search_campus_notices", "status": "done", "result": {"results": [notice]}},
                         {"tool": "search_web", "status": "done", "result": {"outcome": "ok", "sources": [page, snippet]}},
                         {"tool": "search_web", "status": "done", "result": {"outcome": "partial", "sources": [link]}}],
    })
    try:
        bundle = asyncio.run(runner.run(_request()))
    finally:
        runner.close()
    assert bundle.markdown == "先预约[2]，周一开放[1]。"
    assert [s["citation"] for s in bundle.sources] == [1, 2]
    for card, cited in zip(bundle.sources, [page, snippet], strict=True):
        for key in ("citation_marker", "title", "display_url", "excerpt_kind", "level", "excerpt"):
            assert card[key] == cited[key]
    assert [(s["source_id"], s["citation"]) for s in bundle.sources] == [
        (e["source_id"], e["citation"]) for e in bundle.claims[0]["evidence"]
    ]
    assert bundle.ingestion_snippets[snippet["display_url"]]["content"] == snippet["excerpt"]


def test_campus_notice_and_cited_faq_share_one_source_card():
    url = "https://www.ustc.edu.cn/news/1"
    notice = {"title": "官方通知", "source_url": url, "summary": "通知正文"}
    candidate = {"id": "notice:1", "title": "官方通知", "source": url,
                 "content": "通知正文" * 211, "citation_marker": "【K1】"}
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
    assert result.sources[0]["excerpt"] == candidate["content"][:800]
    assert result.sources[0]["excerpt_truncated"] is True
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


@pytest.mark.parametrize(("group", "name_field", "platform_metadata"), [
    ("org_units", "canonical_name", {"unit_type": "research_center"}),
    ("labs", "name", {"leader_name": "合成导师"}),
])
def test_campus_faculty_sources_keep_mentioned_platform_after_five_scholars(group, name_field, platform_metadata):
    from xiaowo_web.chat.runner import _tool_records

    scholars = [
        {"name_zh": f"导师{i}", "faculty_url": f"https://faculty.ustc.edu.cn/mentor{i}"}
        for i in range(1, 7)
    ]
    platform = {
        name_field: "语音及语言信息处理国家工程研究中心",
        **platform_metadata,
        "source_url": "https://nelslip.ustc.edu.cn/",
    }
    other_platform = {
        "canonical_name": "无关研究中心",
        "unit_type": "research_center",
        "source_url": "https://www.ustc.edu.cn/unrelated",
    }
    answer = "、".join(row["name_zh"] for row in scholars) + "、导师7。科研平台：" + platform[name_field]
    records = _tool_records([
        {"tool": "query_faculty_and_org", "status": "done", "result": {"scholars": scholars, "org_units": [other_platform]}},
        {"tool": "query_faculty_and_org", "status": "done", "result": {
            group: [platform, platform], "scholars": [{"name_zh": "导师7", "faculty_url": platform["source_url"]}],
        }},
    ], answer)
    assert [source["display_url"] for source, _ in records] == [
        *(row["faculty_url"] for row in scholars[:4]), platform["source_url"],
    ]
    assert records[-1][0]["title"] == platform[name_field]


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


def test_node_results_without_snippets_fetch_at_most_four_safe_pages(tmp_path):
    from tests.web.test_evidence_pipeline import _page
    from xiaowo_web.evidence.url_security import UrlGuard
    urls = [f"https://www.ustc.edu.cn/news/{i}" for i in range(5)]
    crawler = FakeCrawler({url: _page(url, "官网正文：这是一条公开校园通知。") for url in urls})
    search = FakeSearch([SearchHit("通知", url) for url in urls])
    pipeline = EvidencePipeline(make_settings(tmp_path), search, crawler, extractor=None,
                                url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    result = asyncio.run(pipeline.retrieve("科大通知"))
    assert len(crawler.crawled) == 4 and search.queries == ["科大通知"]
    assert len(result["sources"]) == 5 and result["outcome"] == "partial"
    assert sum(s["excerpt_kind"] == "web_page" for s in result["sources"]) == 4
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


def test_only_current_user_can_select_the_campus_document_for_inspection():
    target = "https://www.teach.ustc.edu.cn/notice/notice-info/20582.html"
    seen = []

    class Pipeline:
        async def retrieve(self, query, *, requested_url=None):
            seen.append((query, requested_url))
            return {"outcome": "empty", "sources": []}

    def graph(question, *, public_search, **kwargs):
        public_search("科大奖项")
        return {"answer": "查阅结果。"}

    runner = LegacyQaRunner(graph, public_pipeline=Pipeline())
    try:
        asyncio.run(runner.run(replace(_request(), question=f"请核对名单 {target} 。", effective_mode="auto")))
        asyncio.run(runner.run(replace(_request(), question="另一份通知", effective_mode="auto",
                                       chat_history=[{"role": "assistant", "content": target}])))
    finally:
        runner.close()
    assert seen == [("科大奖项", target), ("科大奖项", None)]


@pytest.mark.parametrize("url", [
    "https://fixture-user:fixture-value@www.ustc.edu.cn/notice",
    "https://www.ustc.edu.cn/notice?realname=fixture-value",
    "https://www.ustc.edu.cn/notice?%75id=fixture-value",
    "https://www.ustc.edu.cn/notice#fixture-value",
])
def test_public_search_never_sends_private_parts_of_a_literal_link(tmp_path, url):
    from xiaowo_web.evidence.url_security import UrlGuard

    search = FakeSearch([])
    pipeline = EvidencePipeline(make_settings(tmp_path), search, FakeCrawler({}), extractor=None,
                                url_guard=UrlGuard(lambda *_: ["8.8.8.8"]))
    def graph(question, *, public_search, **kwargs):
        public_search(question)
        public_search("校园通知 fixture-value")
        return {"answer": "查阅结果。"}

    runner = LegacyQaRunner(graph, public_pipeline=pipeline)
    try:
        asyncio.run(runner.run(replace(_request(), question=f"核对校园通知 {url}", effective_mode="auto")))
    finally:
        runner.close()
    assert all("fixture-" not in query and "https://" not in query for query in search.queries)
    assert search.queries and all("校园通知" in query for query in search.queries)


def test_model_generated_url_is_removed_before_search_without_a_current_requested_url(tmp_path):
    search = FakeSearch([])
    pipeline = EvidencePipeline(make_settings(tmp_path), search, FakeCrawler({}), extractor=None)

    def graph(question, *, public_search, **kwargs):
        public_search("核对奖项 https://www.ustc.edu.cn/notice?realname=fixture-value")
        return {"answer": "查阅结果。"}

    runner = LegacyQaRunner(graph, public_pipeline=pipeline)
    try:
        asyncio.run(runner.run(replace(_request(), question="核对奖项", effective_mode="auto")))
    finally:
        runner.close()
    assert search.queries == ["核对奖项"]


def test_old_link_parameter_cannot_reappear_as_an_unlabelled_search_term(tmp_path):
    search = FakeSearch([])
    pipeline = EvidencePipeline(make_settings(tmp_path), search, FakeCrawler({}), extractor=None)
    def graph(question, *, public_search, **kwargs):
        public_search("下周的公开通知 fixture-value")
        return {"answer": "查阅结果。"}
    runner = LegacyQaRunner(graph, public_pipeline=pipeline)
    try:
        asyncio.run(runner.run(replace(_request(), question="下周的公开通知", effective_mode="auto",
                                      chat_history=[{"role": "user", "content": "https://www.ustc.edu.cn/notice?realname=fixture-value"}])))
    finally:
        runner.close()
    assert search.queries == ["下周的公开通知"]


_PAGE_PDF = "https://www.teach.ustc.edu.cn/docs/report.pdf"


@pytest.mark.parametrize("question, history, expected", [
    (f"请核查 {_PAGE_PDF} 。第13页办学条件表中的体育馆面积是多少？", [], 13),
    (f"查看 PDF 文件第 13 页。链接是 {_PAGE_PDF}", [], 13),
    (f"{_PAGE_PDF}。请根据第13页的表头和第13页的目标行回答", [], 13),
    (f"请按物理第十三页，而非印刷页码查阅 {_PAGE_PDF}", [], 13),
    (f"请看 {_PAGE_PDF} 的 physical page 13", [], 13),
    (f"请核查 {_PAGE_PDF} 大约在PDF文件第13页", [], None),
    (f"请核查 {_PAGE_PDF} PDF第13页（指印刷页码）", [], None),
    (f"请核查 {_PAGE_PDF} 第13页左右的表", [], None),
    (f"请核查 {_PAGE_PDF} 约第13页的表", [], None),
    (f"请核查 {_PAGE_PDF} 第12页到14页的表", [], None),
    (f"请核查 {_PAGE_PDF} 第12页与14页的表", [], None),
    (f"核对 {_PAGE_PDF} 物理第13页、印刷页码10的表", [], None),
    (f"核对 {_PAGE_PDF} 物理页码：13 的表", [], 13),
    (f"请核查 {_PAGE_PDF} 第12页和第13页", [], None),
    (f"请核查 {_PAGE_PDF} 印刷页码第13页", [], None),
    (f"请核查 {_PAGE_PDF} 第13页（指页脚印刷页码）", [], None),
    (f"这两个文件 {_PAGE_PDF} 及 https://www.ustc.edu.cn/second.pdf 的第13页", [], None),
    ("请核查报告第13页", [{"role": "user", "content": _PAGE_PDF}], None),
    (f"请核查这个 PDF {_PAGE_PDF}", [{"role": "user", "content": "请看第13页"}], None),
    (f"请核查这个 PDF {_PAGE_PDF}。第13页", [{"role": "assistant", "content": "我的成绩是87分"}], None),
    ("请核查 https://www.ustc.edu.cn/report.html 第13页", [], None),
    ("请核查 https://www.ustc.edu.cn/account/report.pdf 第13页", [], None),
    ("请核查 https://www.ustc.edu.cn/report.pdf?uid=fixture-value 第13页", [], None),
    ("请核查 https://example.org/report.pdf 第13页", [], None),
])
def test_physical_pdf_page_is_bound_to_an_explicit_public_document(question, history, expected):
    calls = []
    class Pipeline:
        async def retrieve(self, query, **kwargs):
            calls.append((query, kwargs))
            return {"outcome": "empty", "sources": []}

    def graph(question, *, public_search, **kwargs):
        # The model narrows the query and omits the physical page.
        public_search("办学条件表 体育馆面积")
        return {"answer": "查阅结果。"}

    runner = LegacyQaRunner(graph, public_pipeline=Pipeline())
    try:
        asyncio.run(runner.run(replace(_request(), question=question, effective_mode="auto",
                                      chat_history=history)))
    finally:
        runner.close()
    assert len(calls) == 1
    query, options = calls[0]
    assert "fixture-value" not in query
    assert options.get("requested_page") == expected
    if expected is not None:
        assert options["requested_url"] == _PAGE_PDF
        assert query == "办学条件表 体育馆面积"
