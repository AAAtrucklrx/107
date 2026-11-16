"""Live audit regressions: public tools must reach their existing data sources."""
from types import SimpleNamespace

import pytest

import agents.qa.nodes as nodes
from tools.link_tools import render_link


def state(query, sid=""):
    return {"query": query, "student_id": sid, "intent": "知识问答", "rounds": 0,
            "tool_results": [], "chat_history": [], "thought_log": [],
            "user_profile": {"major": "计算机科学与技术", "grade": "2025级"}}


@pytest.fixture
def known_majors(monkeypatch):
    monkeypatch.setattr(nodes, "_KNOWN_MAJOR_CACHE", ["计算机科学与技术", "物理学"])


@pytest.mark.parametrize("query", [
    "本周有哪些正在报名的校园活动？", "请查询正在报名的讲座活动，列出活动名称和时间。",
])
def test_activity_reaches_tool_from_both_world_gates(monkeypatch, query):
    monkeypatch.setattr(nodes, "classify", lambda q: {"intent": "活动推荐", "top3": []})
    monkeypatch.setattr(nodes, "_get_faq_store", lambda: SimpleNamespace(search=lambda *a, **k: {"found": False, "results": []}))
    assert nodes.is_world_knowledge_query(query) is False
    parsed = nodes.embedding_parse(state(query))
    assert parsed["world_knowledge"] is False
    routed = nodes._direct_tool_route({**state(query), **parsed})
    assert routed["tool_calls"][0]["tool"] == "query_activities"


def test_general_world_question_still_uses_world_gate(monkeypatch):
    monkeypatch.setattr(nodes, "classify", lambda q: {"intent": "世界知识"})
    assert nodes.is_world_knowledge_query("火山活动为什么会发生？") is True


def test_non_campus_activity_advice_still_uses_world_gate(monkeypatch):
    monkeypatch.setattr(nodes, "classify", lambda q: {"intent": "活动推荐"})
    assert nodes.is_world_knowledge_query("推荐一些适合孩子的户外活动") is True


def test_email_address_format_is_not_a_login_entry_query():
    assert nodes._direct_tool_route(state("邮箱地址的格式是什么？")) is None


def test_admissions_preferences_are_not_volunteering_activities(monkeypatch):
    monkeypatch.setattr(nodes, "classify", lambda q: {"intent": "世界知识"})
    assert nodes.is_world_knowledge_query("高考志愿填报有什么建议？") is True
    assert nodes._direct_tool_route(state("科大高考志愿填报有什么建议？")) is None


@pytest.mark.parametrize("sid", ["", "TEST-STUDENT"])
def test_explicit_generic_comparison_keeps_both_majors(known_majors, sid):
    result = nodes._direct_tool_route(state("比较2023级计算机科学与技术和物理学的通用培养方案。", sid))
    assert result["tool_calls"] == [{"tool": "compare_programs", "args": {
        "major_a": "计算机科学与技术", "major_b": "物理学", "grade": "2023"}}]


def test_mail_entry_reaches_specific_official_service():
    result = nodes._direct_tool_route(state("科大邮箱的官方登录入口是什么？"))
    assert result["tool_calls"] == [{"tool": "render_link", "args": {"scene": "邮箱"}}]
    assert render_link.invoke({"scene": "科大邮箱的官方登录入口是什么？"})["url"] == "https://mail.ustc.edu.cn"


def test_mail_result_is_not_requested_twice():
    s = state("科大邮箱的官方登录入口是什么？")
    s["tool_results"] = [{"tool": "render_link", "status": "done"}]
    assert nodes._direct_tool_route(s)["decision"] == "compose"


def test_generic_auth_entry_still_resolves():
    assert render_link.invoke({"scene": "统一认证登录入口"})["url"] == "https://id.ustc.edu.cn"


def test_specific_service_beats_generic_login_keyword():
    assert render_link.invoke({"scene": "科大邮箱的官方登录入口是什么？"})["url"] == "https://mail.ustc.edu.cn"


@pytest.mark.parametrize("sid", ["", "TEST-STUDENT"])
def test_explicit_generic_program_preserves_requested_cohort(known_majors, sid):
    s = state("查看2023级计算机科学与技术专业的通用培养方案。", sid)
    routed = nodes._direct_tool_route(s)
    assert routed["tool_calls"] == [{"tool": "get_my_program", "args": {"major": "计算机科学与技术", "grade": "2023"}}]


def test_generic_program_never_loads_personal_tree(known_majors, monkeypatch):
    def forbidden(*args):
        pytest.fail("Explicit generic query must not load personal data")
    monkeypatch.setattr(nodes, "_load_personal_tree", forbidden)
    monkeypatch.setattr(nodes, "_load_taken_courses", forbidden)
    args = {"major": "计算机科学与技术", "grade": "2023"}
    nodes._enrich_program_args(args, state("查看2023级计算机科学与技术专业的通用培养方案。", "TEST-STUDENT"), "TEST-STUDENT", include_taken=True)
    assert args == {"major": "计算机科学与技术", "grade": "2023"}


def test_anonymous_personal_program_not_reinterpreted_as_generic(known_majors):
    assert nodes._direct_tool_route(state("我的培养方案完成多少了？")) is None
