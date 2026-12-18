"""Synthetic cards retain the DTO's scope and provenance without recomputing data."""
from copy import deepcopy

import pytest

from agents.qa.nodes import _tool_to_structured


def card(tool, payload):
    return _tool_to_structured([{"tool": tool, "status": "done", "result": payload}])[0]


@pytest.mark.parametrize("source,expected", [
    ("real", "教务系统正式成绩单"),
    ("personal_cache", "教务正式成绩单（缓存）"),
    ("fallback", "上次成功读取的教务正式成绩单"),
    ("unavailable", "教务成绩单暂不可用"),
    ("locked", "需登录后读取教务成绩单"),
])
def test_grade_card_uses_exact_source_and_original_scope(source, expected):
    payload = {"grade_contract_version": 2, "source": source,
               "semester": "2025-2026-1", "detail_filter": {"course_name": "合成课程"},
               "fetched_at": "2026-10-29T01:00:00Z", "stale": source == "fallback",
               "overview": {"gpa": 3.81, "completed_credits": 62.5},
               "grades": [{"semester": "2025年秋季学期", "course_name": "合成课程",
                           "credits": 2, "score_display": "优秀", "grade_point": 4.3}]}
    original = deepcopy(payload)
    result = card("query_grade", payload)
    assert result["source_label"] == expected
    assert "2025-2026-1" in result["range_label"] and "合成课程" in result["range_label"]
    assert "官方统计仍为所选学期" in result["range_label"]
    assert result["fetched_at"] == payload["fetched_at"]
    assert result["stale"] is payload["stale"]
    assert result["rows"] == [["2025年秋季学期", "合成课程", "2", "优秀", "4.3"]]
    assert payload == original


def test_unavailable_empty_grade_dto_does_not_fabricate_rows_or_card():
    assert _tool_to_structured([{"tool": "query_grade", "status": "done", "result": {
        "grade_contract_version": 2, "source": "unavailable", "grades": [], "overview": {}}}]) == []


def test_card_without_provenance_does_not_invent_current_source_or_date():
    result = card("search_courses", {"courses": [{"course_name": "合成课"}]})
    assert all(key not in result for key in ("source_label", "range_label", "fetched_at", "stale"))


def test_empty_room_range_is_exact_building_date_time_from_dto():
    result = card("find_empty_room", {"source": "real", "building": "高新B",
        "date": "2026-10-29", "time": "10:00-12:00", "empty_rooms": [{"room": "B101", "free_slots": "10:00-12:00"}]})
    assert result["source_label"] == "教务公开教学资源系统"
    for part in ("高新B", "2026-10-29", "10:00-12:00"):
        assert part in result["range_label"]
    assert "fetched_at" not in result


def test_activity_label_and_refresh_time_are_preserved_verbatim():
    payload = {"source": "本地缓存（青春科大快照）——服务暂不可用", "fetched_at": "2026-10-28 19:30",
               "window_label": "本周日", "activities": [{"name": "合成活动"}]}
    result = card("query_activities", payload)
    assert result["source_label"] == payload["source"]
    assert result["range_label"] == "本周日"
    assert result["fetched_at"] == payload["fetched_at"]
    assert "stale" not in result


def test_program_is_labeled_generic_without_implying_personal_or_live():
    result = card("get_my_program", {"source": "generic", "name": "合成专业方案", "grade": "2025",
        "courses": [{"code": "SYN01", "name": "合成课", "required": True, "credit": 2, "term": "1秋"}]})
    assert result["source_label"] == "专业通用培养方案（非个人方案）"
    assert "合成专业方案" in result["range_label"] and "2025" in result["range_label"]


def test_program_card_keeps_explicit_course_nature_and_distinguishes_missing_from_zero():
    from tools.program_tools import get_my_program

    rows = [{"course": {"nameZh": name, "credits": credit}, "compulsory": flag}
            for name, credit, flag in (("甲", 3, False), ("乙", 3, "false"),
                                       ("丙", 0, "true"), ("丁", None, None))]
    plan = get_my_program.invoke({"major": "合成专业", "personal_tree": {
        "requiredCredits": 3, "children": [{"name": "方向", "planCourses": rows}]}})
    result = card("get_my_program", plan)
    assert [row[2] for row in result["rows"]] == ["选修", "选修", "必修", "待核实"]
    assert result["rows"][2][3] == "0.0" and result["rows"][3][3] == "—"
    assert "毕业要求 3" in result["range_label"] and "所列课程已知学分合计 6" in result["range_label"]


def test_week_view_current_dto_generates_ordered_actual_events_with_range():
    payload = {"week_start": "2026-10-26", "week_end": "2026-11-01", "source": "course_cache",
               "daily": {"周二": {"date": "2026-10-27", "events": [{"title": "合成讨论", "start_time": "14:00", "end_time": "15:00", "location": "合成室"}]},
                         "周一": {"date": "2026-10-26", "events": [{"title": "合成实验", "start_time": "08:00", "end_time": "09:40", "location": "合成楼"}]}}}
    original = deepcopy(payload)
    result = card("get_week_view", payload)
    assert result["rows"] == [["周一 10-26", "08:00~09:40", "合成实验", "合成楼"],
                              ["周二 10-27", "14:00~15:00", "合成讨论", "合成室"]]
    assert "2026-10-26" in result["range_label"] and "2026-11-01" in result["range_label"]
    assert result["source_label"] == "课表缓存与日程记录"
    assert payload == original


def test_week_view_legacy_list_shape_remains_readable():
    result = card("get_week_view", {"daily": {"周一": [{"title": "合成旧日程", "start_time": "08:00", "end_time": "09:00"}]}})
    assert result["rows"][0] == ["周一", "08:00~09:00", "合成旧日程", ""]
