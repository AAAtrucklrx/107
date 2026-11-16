"""A named course review must not expand into the student's entire program."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

import agents.qa.nodes as nodes


@pytest.fixture(autouse=True)
def isolated_catalog(monkeypatch):
    # Routing needs only known names, never a real student's data or network.
    monkeypatch.setattr(nodes, "_KNOWN_MAJOR_CACHE", ["计算机科学与技术", "物理学"])
    monkeypatch.setattr(nodes, "_KNOWN_COLLEGE_CACHE", ["计算机科学与技术学院", "物理学院"])


def state(query, *, sid="SYNTHETIC_STUDENT", llm_down=False, results=()):
    return {"query": query, "student_id": sid, "intent": "教师点评", "rounds": 0,
            "llm_down": llm_down, "tool_results": list(results), "chat_history": [],
            "user_profile": {"major": "计算机科学与技术", "grade": "2025级"}}


@pytest.mark.parametrize("query", [
    "点评我培养方案课程中的“图论”",
    "点评培养方案中的课程‘图论’",
    '点评课程“图论”',
    '请评价课程"图论"',
])
@pytest.mark.parametrize("llm_down", [False, True])
@pytest.mark.parametrize("sid", ["", "SYNTHETIC_STUDENT"])
def test_named_course_review_uses_public_reviews_without_program_or_llm(monkeypatch, query, llm_down, sid):
    def forbidden(*args, **kwargs):
        pytest.fail("Explicit course review must not require a model call")

    monkeypatch.setattr(nodes, "create_llm", forbidden)
    result = nodes.think(state(query, sid=sid, llm_down=llm_down))
    assert result["decision"] == "call_tool"
    assert result["tool_calls"] == [{"tool": "analyze_teacher", "args": {"course": "图论"}}]


@pytest.mark.parametrize("llm_down", [False, True])
def test_unrelated_program_result_cannot_finish_a_course_review(llm_down):
    result = nodes.think(state("点评我培养方案课程中的“图论”", llm_down=llm_down,
                              results=[{"tool": "get_my_program", "status": "done",
                                        "result": {"courses": []}}]))
    assert result["decision"] == "call_tool"
    assert result["tool_calls"] == [{"tool": "analyze_teacher", "args": {"course": "图论"}}]


@pytest.mark.parametrize("llm_down", [False, True])
@pytest.mark.parametrize("status", ["done", "error"])
def test_finished_course_review_is_not_requested_again(llm_down, status):
    result = nodes.think(state("点评我培养方案课程中的“图论”", llm_down=llm_down,
                              results=[{"tool": "analyze_teacher", "status": status,
                                        "result": {"course": "图论"}}]))
    assert result["decision"] == "compose"
    assert result["tool_calls"] == []


@pytest.mark.parametrize("query", [
    "点评培养方案中的课程",
    "点评我的培养方案",
    "点评课程“这门课”",
    "点评课程“图论”和“线性代数”",
    "课程评价机制有什么作用",
    "不要点评课程“图论”",
    "先列出我的完整培养方案，再点评课程“图论”",
    "点评课程“图论”，再列出我的完整培养方案",
])
def test_ambiguous_or_non_review_request_does_not_guess_a_course(query):
    result = nodes._direct_tool_route(state(query))
    assert not result or all(call["tool"] != "analyze_teacher" for call in result["tool_calls"])


@pytest.mark.parametrize("query", ["这个设计还需要补什么", "这段介绍还要补哪些内容"])
def test_non_academic_additions_do_not_fetch_a_program(query):
    result = nodes._direct_tool_route(state(query))
    assert result is None


@pytest.mark.parametrize("query,tool", [
    ("我的培养方案是什么", "get_my_program"),
    ("我的培养方案完成多少了", "get_program_progress"),
    ("我想转去物理学院，需要补什么", "get_program_progress"),
])
def test_actual_program_queries_keep_their_existing_routes(query, tool):
    result = nodes._direct_tool_route(state(query))
    assert result["tool_calls"][0]["tool"] == tool


@pytest.mark.parametrize("query", ["点评我培养方案课程中的“图论”", "点评课程“图论”"])
@pytest.mark.parametrize("intent", ["知识问答", "世界知识"])
def test_explicit_review_reaches_tools_even_when_classifier_disagrees(monkeypatch, query, intent):
    monkeypatch.setattr(nodes, "classify", lambda _: {"intent": intent, "top3": []})
    monkeypatch.setattr(nodes, "_get_faq_store", lambda: SimpleNamespace(
        search=lambda *args, **kwargs: {"found": False, "results": []}))
    assert nodes.is_world_knowledge_query(query) is False
    parsed = nodes.embedding_parse(state(query))
    assert parsed["world_knowledge"] is False
    result = nodes.think({**state(query), **parsed})
    assert result["tool_calls"] == [{"tool": "analyze_teacher", "args": {"course": "图论"}}]
