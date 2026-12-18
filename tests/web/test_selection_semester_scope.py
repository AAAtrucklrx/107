"""Selection queries must use the requested school semester, including on failure."""
from types import SimpleNamespace

import pytest

from tools import course_tools


@pytest.fixture
def school(monkeypatch):
    client = SimpleNamespace(
        is_logged_in=True, student_id="TEST-OWN", session=SimpleNamespace(cookies={}),
        get_grade_semesters=lambda: [
            {"id": "501", "nameZh": "2030年春季学期", "current": False},
            {"id": 502, "nameZh": "2030年秋季学期", "current": True},
        ],
        get_course_selection=lambda term: {"data": [{"courseName": f"课程{term}"}]},
    )
    monkeypatch.setattr("services.jw_session.current_client", lambda: client)
    monkeypatch.setattr(course_tools, "_OFFLINE", False)
    monkeypatch.setattr(course_tools, "_catalog", lambda: pytest.fail("unexpected catalog query"))
    monkeypatch.setattr(course_tools, "_local_courses_current_semester",
                        lambda sid: pytest.fail("unexpected current-semester cache"))
    return client


def selection(**args):
    return course_tools.query_course_selection.invoke({"student_id": "TEST-OWN", **args})


@pytest.mark.parametrize("semester", ["2030年春季学期", "501", "2029-2030-2"])
def test_explicit_semester_uses_school_id_and_returns_canonical_name(school, semester):
    result = selection(semester=semester)
    assert result["source"] == "real"
    assert result["semester"] == "2030年春季学期" and result["semester_id"] == 501
    assert result["selections"][0]["course_name"] == "课程501"


def test_confirmed_empty_semester_is_not_a_failed_read(school):
    school.get_course_selection = lambda term: {"data": []}
    result = selection(semester="501")
    assert result["source"] == "real" and result["selections"] == []
    assert result["semester"] == "2030年春季学期"


@pytest.mark.parametrize("payload", [{"error": "unavailable"}, {"data": [{}]}, None])
def test_failed_historical_read_never_uses_current_courses(school, payload):
    school.get_course_selection = lambda term: payload
    result = selection(semester="501")
    assert result["source"] == "unavailable" and result["selections"] == []
    assert result["semester"] == "2030年春季学期" and result["message"]


@pytest.mark.parametrize("semester", ["999", "全部学期", "2030年春季学期"])
def test_unlisted_or_ambiguous_term_never_reaches_selection_endpoint(school, semester):
    school.get_grade_semesters = lambda: [
        {"id": 501, "nameZh": "2030年春季学期"}, {"id": 503, "nameZh": "2030年春季学期"}]
    school.get_course_selection = lambda term: pytest.fail("unverified semester")
    assert selection(semester=semester)["source"] == "unavailable"


def test_current_scope_keeps_the_existing_cache_fallback(school, monkeypatch):
    result = selection()
    assert result["semester"] == "2030年秋季学期" and result["semester_id"] == 502
    school.get_course_selection = lambda term: {"error": "unavailable"}
    monkeypatch.setattr(course_tools, "_local_courses_current_semester", lambda sid: {
        "courses": [{"course_name": "本学期缓存课程"}], "source": "course_cache",
        "semester": "2030年秋季学期", "message": ""})
    assert selection()["selections"][0]["course_name"] == "本学期缓存课程"


def test_unmatched_semester_can_be_corrected_in_the_same_turn(monkeypatch, school):
    from tests.test_unified_qa import Model, reply, run
    tool = course_tools.query_course_selection
    model = Model([reply("", ("query_course_selection", {"semester": "上学期"})),
                   reply("", ("query_course_selection", {"semester": "501"})), reply("课程501。")])
    r = run(monkeypatch, model, {"query_course_selection": tool}, query="查上学期的选课",
            student_id=school.student_id)
    initial, corrected = [entry["result"] for entry in r["tool_results"]]
    assert initial["outcome"] == "needs_input" and "2030年春季学期" in model.seen[1][-1].content
    assert corrected["source"] == "real" and corrected["semester_id"] == 501
