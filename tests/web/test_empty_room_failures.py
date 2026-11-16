"""空教室必须区分上游故障、缺失数据和真实占用结果。"""

from types import SimpleNamespace

import pytest

from tools import course_tools


def _query(monkeypatch, payload, building="三教", rooms=("101",)):
    def get_timetable(date_str):
        assert date_str == "2026-10-27"
        if isinstance(payload, Exception):
            raise payload
        return payload

    monkeypatch.setattr(
        course_tools, "_catalog", lambda: SimpleNamespace(
            get_timetable=get_timetable,
            get_classrooms=lambda: {"rooms": [{"cn": name, "buildingCode": "3"} for name in rooms],
                                    "version": "synthetic-v1"})
    )
    return course_tools.find_empty_room.invoke(
        {"building": building, "time_desc": "2026-10-27下午"}
    )


@pytest.mark.parametrize("payload", [
    {"error": "HTTP 错误: 502"},
    RuntimeError("private upstream detail"),
])
def test_upstream_failure_is_not_reported_as_no_free_rooms(monkeypatch, payload):
    out = _query(monkeypatch, payload)
    assert out["error_code"] == "CLASSROOM_UPSTREAM_UNAVAILABLE"
    assert "未能取得实时占用数据" in out["error"]
    assert out["source"] == "fallback"
    assert out["empty_rooms"] == [] and out["count"] == 0
    assert "catalog.ustc.edu.cn" in out["message"]
    assert "private upstream detail" not in str(out)
    assert out["source_url"] == "https://catalog.ustc.edu.cn/query/classroom"


@pytest.mark.parametrize("payload", [
    None, [], {}, {"timetable": None}, {"timetable": {}},
    {"timetable": {"lessons": {}}},
    {"timetable": {"lessons": [None]}},
])
def test_malformed_response_does_not_become_a_real_zero_result(monkeypatch, payload):
    out = _query(monkeypatch, payload)
    assert out["error_code"] == "CLASSROOM_INVALID_RESPONSE"
    assert out["source"] == "fallback"
    assert out["empty_rooms"] == []


@pytest.mark.parametrize("lessons", [[], [
    {"buildingCode": 1, "classroomName": "101", "start": "14:00", "end": "16:00"},
]])
def test_absent_inventory_never_means_the_entire_building_is_free(monkeypatch, lessons):
    out = _query(monkeypatch, {"timetable": {
        "lessons": lessons, "tmpLessons": [], "roomOccupies": [],
        "exams": [], "makeupExams": [], "tmpExams": [],
    }}, rooms=())
    assert out["error_code"] == "CLASSROOM_INVENTORY_UNAVAILABLE"
    assert out["source"] == "fallback"
    assert out["count"] == 0 and out["empty_rooms"] == []
    assert "无法核实" in out["message"]


def test_unknown_building_is_rejected_before_contacting_the_school(monkeypatch):
    def unexpected_catalog():
        pytest.fail("未知教学楼不应请求学校接口")

    monkeypatch.setattr(course_tools, "_catalog", unexpected_catalog)
    out = course_tools.find_empty_room.invoke(
        {"building": "不存在的教学楼", "time_desc": "今天下午"}
    )
    assert out["error_code"] == "UNKNOWN_BUILDING"
    assert out["source"] == "fallback"
    assert "教学楼" in out["message"]


def test_valid_occupancy_still_yields_only_confirmed_free_rooms(monkeypatch):
    out = _query(monkeypatch, {"timetable": {
        "lessons": [
            {"buildingCode": 3, "classroomName": "101", "start": "08:00", "end": "12:00"},
            {"buildingCode": 3, "classroomName": "102", "start": "15:00", "end": "17:00"},
        ],
        "tmpLessons": [],
        "roomOccupies": [
            {"buildingCode": 3, "classroomName": "101", "start": "18:00", "end": "20:00"},
        ],
        "exams": [], "makeupExams": [], "tmpExams": [],
    }}, rooms=("101", "102"))
    assert "error" not in out
    assert out["source"] == "real"
    assert [(r["room"], r["free_slots"]) for r in out["empty_rooms"]] == [("101", "14:00-18:00")]
    assert out["total_rooms"] == 2 and out["occupied_rooms"] == 1


def test_real_fully_occupied_result_is_not_an_upstream_error(monkeypatch):
    out = _query(monkeypatch, {"timetable": {"lessons": [
        {"buildingCode": 3, "classroomName": "101", "start": "14:00", "end": "18:00"},
    ], "tmpLessons": [], "roomOccupies": [],
        "exams": [], "makeupExams": [], "tmpExams": []}})
    assert "error" not in out
    assert out["source"] == "real" and out["count"] == 0
    assert out["total_rooms"] == 1 and out["occupied_rooms"] == 1


@pytest.mark.parametrize("missing", [
    "lessons", "tmpLessons", "roomOccupies", "exams", "makeupExams", "tmpExams",
])
def test_partial_occupancy_collections_do_not_prove_a_room_is_free(monkeypatch, missing):
    timetable = {
        "lessons": [
            {"buildingCode": 3, "classroomName": "101", "start": "8:00", "end": "12:00"},
        ],
        "tmpLessons": [], "roomOccupies": [],
        "exams": [], "makeupExams": [], "tmpExams": [],
    }
    del timetable[missing]
    out = _query(monkeypatch, {"timetable": timetable})
    assert out["error_code"] == "CLASSROOM_INVALID_RESPONSE"
    assert out["source"] == "fallback" and out["empty_rooms"] == []


@pytest.mark.parametrize("start,end", [
    ("8:00", None), ("8:00", "not-time"), ("8:00", ""),
    (None, "12:00"), ("not-time", "12:00"), ("", "12:00"),
    ("-1:00", "12:00"), ("8:00", "25:00"), ("8:00", "24:01"),
    ("8:00", "12:60"), ("18:00", "14:00"), ("15:00", "15:00"),
    (800, 1200), (":1", "23:59"),
])
def test_malformed_occupancy_times_never_produce_a_free_room(monkeypatch, start, end):
    out = _query(monkeypatch, {"timetable": {
        "lessons": [
            {"buildingCode": 3, "classroomName": "101", "start": start, "end": end},
        ],
        "tmpLessons": [], "roomOccupies": [],
        "exams": [], "makeupExams": [], "tmpExams": [],
    }})
    assert out["error_code"] == "CLASSROOM_INVALID_RESPONSE"
    assert out["source"] == "fallback" and out["empty_rooms"] == []


def test_target_building_record_without_room_is_not_ignored(monkeypatch):
    out = _query(monkeypatch, {"timetable": {
        "lessons": [
            {"buildingCode": 3, "classroomName": "101", "start": "8:00", "end": "12:00"},
            {"buildingCode": 3, "classroomName": None, "start": "14:00", "end": "18:00"},
        ],
        "tmpLessons": [], "roomOccupies": [],
        "exams": [], "makeupExams": [], "tmpExams": [],
    }})
    assert out["error_code"] == "CLASSROOM_INVALID_RESPONSE"
    assert out["empty_rooms"] == []


@pytest.mark.parametrize("exam_kind", ["exams", "makeupExams", "tmpExams"])
def test_exam_occupancy_prevents_a_false_free_room(monkeypatch, exam_kind):
    timetable = {
        "lessons": [
            {"buildingCode": 3, "classroomName": "101", "start": "8:00", "end": "12:00"},
        ],
        "tmpLessons": [], "roomOccupies": [],
        "exams": [], "makeupExams": [], "tmpExams": [],
    }
    timetable[exam_kind] = [
        {"buildingCode": 3, "classroomName": "101", "start": "15:00", "end": "17:00"},
    ]
    out = _query(monkeypatch, {"timetable": timetable})
    assert "error" not in out and out["source"] == "real"
    assert out["count"] == 0 and out["empty_rooms"] == []
    assert out["occupied_rooms"] == 1


def test_another_buildings_invalid_time_does_not_invalidate_target_data(monkeypatch):
    out = _query(monkeypatch, {"timetable": {
        "lessons": [
            {"buildingCode": 3, "classroomName": "101", "start": "8:00", "end": "12:00"},
        ],
        "tmpLessons": [],
        "roomOccupies": [
            {"buildingCode": 5, "classroomName": "5105", "start": ":0", "end": "23:59"},
        ],
        "exams": [], "makeupExams": [], "tmpExams": [],
    }})
    assert "error" not in out and out["source"] == "real"
    assert [(r["room"], r["free_slots"]) for r in out["empty_rooms"]] == [("101", "14:00-18:00")]
