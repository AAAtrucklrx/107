"""Measure what reaches the model while preserving the user's original evidence."""
import json

import pytest

from agents.qa import nodes, results
from tests.test_agent_policy import names
from tests.test_unified_qa import Model, reply, run


@pytest.mark.parametrize("force", [True, False])
def test_service_lookup_keeps_public_sources_without_sending_the_transcript_menu(monkeypatch, force):
    model = Model([reply("请补充站点名称。")])
    run(monkeypatch, model, query="帮我查学校服务站的预约方式和主管科室", student_id="demo",
        knowledge_search=lambda query: {}, public_search=lambda query: {}, force_web=force)
    assert {"search_faq", "search_web", "search_campus_notices", "expand_tools"} <= names(model)
    assert not {"query_grade", "add_event", "get_course_reviews"} & names(model)


def test_public_followup_can_expand_and_cross_domains(monkeypatch):
    model = Model([reply("", ("search_faq", {"query": "服务台"})), reply("", ("expand_tools", {})),
                   reply("还需要楼名。")])
    result = run(monkeypatch, model, query="查一下那里", student_id="demo",
                 knowledge_search=lambda query: {"found": True, "results": [{"content": "去教室查看"}]})
    assert result["rounds"] == 1 and result["answer"] == "还需要楼名。"
    assert "find_empty_room" in names(model) and "find_empty_room" not in names(model, 1)
    assert "expand_tools" in names(model, 1) and "find_empty_room" in names(model, 2)


def test_compound_review_menu_still_offers_unfinished_goals(monkeypatch):
    model = Model([reply("请补充学期。")])
    run(monkeypatch, model, query="查本学期在修的课，逐门列评课人数，再核对考场和培养进度", student_id="demo")
    assert {"query_course_selection", "get_course_reviews", "query_exam", "get_program_progress"} <= names(model)
    review = next(s["function"] for s in model.choices[0][0] if s["function"]["name"] == "get_course_reviews")
    assert "limit=0" in review["description"] and "原文" in review["description"]


@pytest.mark.parametrize("source,label", [("jw_personal", "教务个人考试安排"), ("real", "全校考试目录")])
def test_exam_card_and_model_use_the_same_scope(source, label):
    data = {"source": source, "exams": [{"course": "图论"}]}
    entry = {"tool": "query_exam", "status": "done", "result": data}
    card = nodes._tool_to_structured([entry])[0]
    view = results.model_data("query_exam", data)
    assert label in card["source_label"] == view["source"]
    assert data["source"] == source


def test_catalog_exact_total_is_not_a_lower_bound_or_the_number_shown():
    data = {"source": "jw_lesson_search", "total": 72, "count": 1, "truncated": True, "matched_at_least": 57,
            "lessons": [{"course_name": "光学", "teachers": ["李老师"]}]}
    view = results.model_data("search_all_lessons", data)
    assert "总数 72" in view["匹配范围"] and "仅展示部分" in view["匹配范围"]
    assert "至少" not in view["匹配范围"] and view["lessons"] == data["lessons"]
    assert not {"matched_at_least", "truncated", "total"} & view.keys()


def test_official_grade_rows_need_one_header_and_keep_every_value():
    grades = [{"course_name": f"课程{i}", "score_display": "缓考" if i == 2 else str(i),
               "score": None if i == 2 else i, "grade_point": 0, "passed": False,
               "semester": "大二秋", "lesson_code": f"000{i}"} for i in range(60)]
    data = {"grade_contract_version": 2, "grades": grades, "overview": {"gpa": 2.7}, "semester": "全部学期"}
    view = results.model_data("query_grade", data)
    assert len(json.dumps(view, ensure_ascii=False)) < .65 * len(json.dumps(data, ensure_ascii=False))
    assert view["overview"] == data["overview"] and view["semester"] == data["semester"]
    assert view["grades"]["列"] == ["课程", "教务显示成绩", "分数", "绩点", "是否通过", "学期", "教学班号"]
    assert view["grades"]["行"] == [list(row.values()) for row in grades]
    assert data["grades"][2]["score_display"] == "缓考"


def test_unequal_activity_lists_are_distinct():
    data = {"activities": [{"name": "合唱"}], "pending_activities": [{"name": "排球"}]}
    assert results.model_data("get_my_young_pending", data) == data
    data["pending_activities"] = data["activities"].copy()
    view = results.model_data("get_my_young_pending", data)
    assert str(view).count("合唱") == 1 and "pending_activities" in data


def test_known_progress_preserves_zeroes_and_units():
    view = results.model_data("get_program_progress", {
        "required_total": 2, "required_taken": 0, "taken_courses_known": True,
        "credits_taken": 0, "percent": 0, "credits_required": 6, "graduation_required_credits": 160})
    assert view["已取得已修记录"] and view["已修必修学分"] == view["必修完成度（%）"] == 0
    assert view["必修门数"] == 2 and view["必修要求（学分）"] == 6 and view["毕业总要求（学分）"] == 160


def test_partial_calendar_does_not_authorize_attendance():
    view = results.model_data("get_day_view", {"outcome": "partial", "source": "calendar",
                                               "events": [{"title": "社团讨论"}]})
    assert "社团讨论" in str(view) and "空闲" in view["可确认范围"] and "可以参加" in view["可确认范围"]


def test_different_grade_columns_keep_all_rows_and_raw_values():
    data = {"grades": [{"score": 0}, {"score": None}, {"score": 85, "message": "复核中"}]}
    assert results.model_data("query_grade", data) == data


def test_grade_header_follows_column_names_even_when_rows_change_order():
    rows = [{"score": 90, "passed": True}, {"passed": False, "score": 0}, {"score": None, "passed": None}]
    view = results.model_data("query_grade", {"grades": rows})
    assert view["grades"] == {"列": ["分数", "是否通过"], "行": [[90, True], [0, False], [None, "未知"]]}
    assert rows[-1]["passed"] is None


def test_omitted_reviews_are_distinct_from_a_lookup_with_no_comments(monkeypatch):
    from langchain_core.tools import tool

    @tool
    def get_course_reviews(course_name: str, limit: int = 6) -> dict:
        """Synthetic page with scores."""
        return {"course_name": course_name, "teacher": "王老师", "rate_count": 8,
                "rating_avg": 8.2, "reviews": [], "count": 0}

    model = Model([reply("", ("get_course_reviews", {"course_name": "光学", "limit": 0}),
                          ("get_course_reviews", {"course_name": "声学"})), reply("已查。")])
    answer = run(monkeypatch, model, {"get_course_reviews": get_course_reviews}, query="查光学评分和声学评课原文")
    stats, detail = [json.loads(m.content) for m in model.seen[1] if m.type == "tool"]
    assert not {"reviews", "count"} & stats.keys()
    assert stats["本页评价人数"] == 8 and "未查询" in stats["查询范围"]
    for result in (stats, detail):
        assert result["本页任课教师"] == "王老师" and result["本页平均评分"] == 8.2
        assert not {"rate_count", "rating_avg"} & result.keys()
    assert detail["reviews"] == [] and detail["count"] == 0
    assert answer["tool_results"][0]["result"]["reviews"] == []
    assert answer["tool_results"][0]["result"]["teacher"] == "王老师"
