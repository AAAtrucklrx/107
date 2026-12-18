"""The model gets useful evidence, not the internal storage representation."""
import json

import pytest
from langchain_core.tools import tool

from agents.qa import unified
from tests.test_unified_qa import Model, reply, run


def normalize(name, result):
    return unified._normalize_result({"tool": name, "status": "done", "result": result})


@pytest.mark.parametrize("name,fields,outcome", [
    ("query_exam", {"exams": [], "source": "fallback"}, "unavailable"),
    ("get_semester_list", {"semesters": [], "source": "fallback"}, "unavailable"),
    ("search_all_lessons", {"lessons": [], "source": "fallback"}, "unavailable"),
    ("query_course_selection", {"selections": [], "source": "real"}, "empty"),
    ("search_all_lessons", {"lessons": [], "source": "jw_lesson_search"}, "empty"),
    ("recommend_courses", {"recommendations": [], "groups": {}}, "empty"),
    ("query_exam", {"exams": [], "source": "jw_personal"}, "empty"),
    ("query_grade", {"source": "unavailable", "error_code": "GRADE_SEMESTER_UNKNOWN"}, "needs_input"),
    ("query_grade", {"grades": [{"score": 0}], "source": "fallback"}, "ok"),
    ("get_course_reviews", {"rating_avg": 0, "rate_count": 7, "reviews": []}, "ok"),
    ("add_event", {"success": True, "event_id": 3, "source": "unavailable",
                   "course_check_complete": False}, "ok"),
    ("get_day_view", {"events": [{"title": "组会"}], "source": "calendar"}, "partial"),
    ("get_week_view", {"total_events": 3, "source": "unavailable"}, "partial"),
    ("query_schedule", {"courses": [{"course_name": "图论"}], "complete": False}, "partial"),
    ("search_all_lessons", {"lessons": [{}], "truncated": True, "matched_at_least": 55}, "partial"),
    ("get_program_progress", {"taken_courses_known": False, "credits_taken": 0}, "partial"),
    ("query_grade", {"outcome": "auth_required", "source": "real", "grades": []}, "auth_required"),
])
def test_evidence_status(name, fields, outcome):
    assert normalize(name, fields)["result"]["outcome"] == outcome


def test_summary_keeps_scope_limits_and_cache_age():
    payload = {"source": "real", "stale": True, "complete": False, "fetched_at": "2026-12-01",
               "limitations": ["考场尚未确认"], "exams": [{"course": "光学", "location": "甲" * 900}]}
    entry = normalize("query_exam", payload)
    raw = unified._compact_tool_message(entry, 350)
    view = json.loads(raw)
    assert len(raw) <= 350 and view["仅提供摘要"]
    assert "全校考试目录" in view["source"] and view["complete"] is False and view["stale"]
    assert "实时" not in raw and "考场尚未确认" in raw and "2026-12-01" in raw
    assert len(unified._compact_tool_message(entry, 100)) <= 100
    data = {"total": None, "matched_at_least": 57, "truncated": True, "lessons": [{"schedule": "甲" * 900}]}
    short = json.loads(unified._compact_tool_message(normalize("search_all_lessons", data), 350))
    assert "至少 57" in short["匹配范围"] and "未知" in short["匹配范围"]
    assert "仅展示部分" in short["匹配范围"] and "matched_at_least" not in str(short)


def test_unknown_credit_records_keep_requirements_without_pretend_zeroes(monkeypatch):
    @tool
    def get_program_progress(major: str, grade: str) -> dict:
        """Read sample credit data."""
        return {"taken_courses_known": False, "credits_taken": 0, "required_taken": 0, "required_total": 2,
                "credits_required": 96, "graduation_required_credits": 160, "percent": 0,
                "required_remaining": [{"name": "算法"}], "modules_progress": [{"category": "基础", "taken": 0}]}

    monkeypatch.setattr(unified.nodes, "_enrich_program_args", lambda *args, **kwargs: None)
    model = Model([reply("", ("get_program_progress", {})), reply("已修未知。")])
    r = run(monkeypatch, model, {"get_program_progress": get_program_progress}, query="查培养进度",
            student_id="demo", user_profile={"major": "数学", "grade": "2025级"})
    view = json.loads(model.seen[-1][-1].content)
    assert not {"credits_taken", "required_taken", "percent", "required_remaining", "modules_progress"} & view.keys()
    assert view["必修要求（学分）"] == 96 and view["毕业总要求（学分）"] == 160
    assert view["已取得已修记录"] is False and "算法" in str(view)
    assert view["必修门数"] == 2 and "未知" in view["已修学分及必修缺口"]
    original = r["tool_results"][0]["result"]
    assert original["credits_taken"] == 0 and original["required_remaining"][0]["name"] == "算法"


def test_model_sees_one_copy_of_repeated_rows_without_changing_tool_data(monkeypatch):
    calendar = {"term": "模拟学期", "days": ["日历标记"] * 10}
    @tool
    def query_schedule(student_id: str) -> dict:
        """Read synthetic schedule."""
        return {"calendar": calendar, "courses": [
            {"course_name": "光学", "schedule_calendar": calendar},
            {"course_name": "力学", "schedule_calendar": {"term": "特殊学期"}}]}

    model = Model([reply("", ("query_schedule", {})), reply("已查到。")])
    r = run(monkeypatch, model, {"query_schedule": query_schedule}, query="查本学期课表", student_id="demo")
    view = json.loads(model.seen[-1][-1].content)
    assert view["calendar"] == calendar and "schedule_calendar" not in view["courses"][0]
    assert view["courses"][1]["schedule_calendar"]["term"] == "特殊学期"
    assert r["tool_results"][0]["result"]["courses"][0]["schedule_calendar"] == calendar
    assert len(r["tool_results"][0]["result"]["courses"]) == 2


def test_recommendations_keep_group_membership_and_distinct_rows(monkeypatch):
    item = {"name": "光学", "reasons": ["模拟理由"]}
    @tool
    def recommend_courses(major: str = "", grade: str = "") -> dict:
        """Read sample recommendation."""
        return {"recommendations": [item], "groups": {"elective": [item]}, "limitations": ["样本少"]}

    monkeypatch.setattr(unified.nodes, "_enrich_recommend_args", lambda *args: None)
    model = Model([reply("", ("recommend_courses", {})), reply("查到了。")])
    r = run(monkeypatch, model, {"recommend_courses": recommend_courses}, query="推荐课程")
    view = json.loads(model.seen[-1][-1].content)
    assert str(view).count("模拟理由") == 1 and "elective" in str(view) and "样本少" in str(view)
    assert r["tool_results"][0]["result"]["recommendations"] == [item]
    assert r["structured"][0]["rows"][0][0] == "光学"
