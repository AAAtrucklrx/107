import json

import pytest

from langchain_core.messages import ToolMessage
from langchain_core.tools import tool

from tests.test_unified_qa import Model, reply, run


@pytest.mark.parametrize("overflow", [False, True], ids=["full_up_to_80k", "summary_above_80k"])
def test_large_campus_and_web_results_keep_evidence_in_the_next_model_turn(monkeypatch, overflow):
    long_detail = "补充说明。" * (18_000 if overflow else 6_500)
    faculty_url = "https://faculty.ustc.edu.cn/example/zh_CN/index.htm"
    notice_url = "https://www.teach.ustc.edu.cn/notice/example.html"
    web_url = "https://www.ustc.edu.cn/news/example.pdf"

    @tool
    def query_faculty_and_org(query: str) -> dict:
        """查询校内师资。"""
        return {"found": True, "match_mode": "org_fallback", "scholars": [{
            "name_zh": "示例导师", "title": "副教授", "org_unit": "示例学院",
            "research_areas": "几何光学。" + long_detail, "faculty_url": faculty_url,
        }], "org_units": [], "labs": []}

    @tool
    def search_campus_notices(query: str) -> dict:
        """查询校内公告。"""
        return {"found": True, "results": [{
            "title": "光学项目申报", "department": "科研部", "published_at": "2026-11-30",
            "summary": "申报材料须经院系审核。" + long_detail, "source_url": notice_url,
        }]}

    def search(query: str) -> dict:
        return {"outcome": "ok", "sources": [{
            "title": "光学项目附件", "display_url": web_url, "excerpt_kind": "web_page",
            "excerpt": "附件列出申请资格。" + long_detail,
        }]}

    model = Model([
        reply("", ("query_faculty_and_org", {"query": "光学"}),
              ("search_campus_notices", {"query": "光学项目"}),
              ("search_web", {"query": "光学项目附件"})),
        reply("申请资格见项目附件。【W1】"),
    ])
    result = run(monkeypatch, model, {
        "query_faculty_and_org": query_faculty_and_org, "search_campus_notices": search_campus_notices,
    }, public_search=search)

    assert result["answer"] == "申请资格见项目附件。【W1】"
    assert [source["display_url"] for source in result["web_sources"]] == [web_url]
    messages = [json.loads(msg.content) for msg in model.seen[1] if isinstance(msg, ToolMessage)]
    assert len(messages) == 3
    expected = [
        ("示例导师", "示例学院", "几何光学", "按院系", "方向", "核实", faculty_url),
        ("光学项目申报", "科研部", "2026-11-30", "申报材料须经院系审核", notice_url),
        ("【W1】", "光学项目附件", "web_page", "附件列出申请资格", web_url),
    ]
    for message, fields in zip(messages, expected, strict=True):
        assert "org_fallback" not in str(message)
        if overflow:
            assert message["仅提供摘要"] is True
            assert len(message["summary"]) <= 64_000
            context = message["summary"]
        else:
            assert "仅提供摘要" not in message
            context = json.dumps(message, ensure_ascii=False)
            assert long_detail in context
        assert all(value in context for value in fields)
    assert result["web_sources"][0]["excerpt"].endswith(long_detail)


def test_two_full_search_batches_stay_within_context_and_keep_every_marker_and_url(monkeypatch):
    def search(query: str) -> dict:
        return {"sources": [
            {"title": f"独立资料{i}", "display_url": f"https://example.org/{query}/{i}",
             "excerpt_kind": "web_page", "excerpt": "证据内容" * 2_200}
            for i in range(10)
        ]}
    calls = [("search_web", {"query": f"公共资料{i}"}) for i in range(6)]
    model = Model([reply("", *calls[:3]), reply("", *calls[3:]), reply("引用末条【W60】。")])
    result = run(monkeypatch, model, {}, public_search=search)
    assert result["rounds"] == 2 and result["answer"] == "引用末条【W60】。"
    final_messages = model.seen[-1]
    schema_length = len(json.dumps(model.choices[-1][0], ensure_ascii=False))
    assert sum(len(msg.content) for msg in final_messages) + schema_length <= 116_000
    for index, message in enumerate(msg for msg in final_messages if isinstance(msg, ToolMessage)):
        for i in range(10):
            assert f"【W{10 * index + i + 1}】" in message.content
            assert f"https://example.org/公共资料{index}/{i}" in message.content
