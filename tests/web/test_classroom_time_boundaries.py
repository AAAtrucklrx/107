"""Exact classroom windows, using synthetic occupancy only (no school access)."""
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from tools import course_tools
from tools.api_client import resolve_building
from utils import time_parser


@pytest.fixture
def reference_day(monkeypatch):
    monkeypatch.setattr(time_parser, "semester_today", lambda: date(2026, 10, 29))


def _catalog(monkeypatch, start="14:00", end="16:00"):
    queries = []
    timetable = {key: [] for key in ("lessons", "tmpLessons", "roomOccupies", "exams", "makeupExams", "tmpExams")}
    timetable["lessons"] = [
        {"buildingCode": 12, "classroomName": "SYNTHETIC101", "start": start, "end": end},
        {"buildingCode": 12, "classroomName": "SYNTHETIC102", "start": "06:00", "end": "07:00"},
    ]
    def get_timetable(day):
        queries.append(day)
        return {"timetable": timetable}
    monkeypatch.setattr(course_tools, "_catalog", lambda: SimpleNamespace(
        get_timetable=get_timetable,
        get_classrooms=lambda: {"rooms": [
            {"cn": "SYNTHETIC101", "buildingCode": "12"},
            {"cn": "SYNTHETIC102", "buildingCode": "12"}], "version": "synthetic-v1"}))
    return queries


@pytest.mark.parametrize("text", [
    "今天10:00到明天12:00", "2026-10-29 10:00到2026-10-30 12:00",
    "今天23:00到01:00", "今天下午到明天上午", "今天10:00", "今天下午3点",
    "2026-02-30 10:00到12:00", "今天25:00到26:00",
    "今天10:00到10:00", "今天10:00到11:00以及14:00到15:00",
])
def test_ambiguous_missing_or_cross_day_window_never_queries_school(monkeypatch, reference_day, text):
    monkeypatch.setattr(course_tools, "_catalog", lambda: pytest.fail("invalid window must not reach school"))
    result = course_tools.find_empty_room.invoke({"building": "高新B", "time_desc": text})
    assert result["error_code"] == "INVALID_TIME_RANGE"
    assert result["empty_rooms"] == []
    assert result["source"] != "real"


@pytest.mark.parametrize(("text", "start", "end", "window"), [
    ("今天下午 3:00到5:00", "14:00", "16:00", "15:00-17:00"),
    ("今天下午14:00到16:00", "14:00", "16:00", "14:00-16:00"),
    ("今天上午11点到13:00", "11:30", "12:00", "11:00-13:00"),
    ("今天晚上8到10点", "20:30", "21:00", "20:00-22:00"),
    ("今天10：00到12：00", "11:00", "12:00", "10:00-12:00"),
    ("今天下午", "14:00", "16:00", "14:00-18:00"),
    ("2026-10-29 10:00到2026-10-29 12:00", "10:30", "11:00", "10:00-12:00"),
])
def test_clock_window_controls_actual_occupancy(monkeypatch, reference_day, text, start, end, window):
    dates = _catalog(monkeypatch, start, end)
    result = course_tools.find_empty_room.invoke({"building": "高新B", "time_desc": text})
    assert result["source"] == "real"
    assert dates == ["2026-10-29"]
    assert window in result["time"]
    assert [room["room"] for room in result["empty_rooms"]] == ["SYNTHETIC102"]


@pytest.mark.parametrize("building", ["高新b", "高新 B", "高新Ｂ楼", "高新校区图书教育中心B楼"])
def test_normalized_building_selects_actual_b_occupancy(monkeypatch, reference_day, building):
    _catalog(monkeypatch)
    result = course_tools.find_empty_room.invoke({"building": building, "time_desc": "今天14:00到16:00"})
    assert result["source"] == "real"
    assert result["building"] == "高新B"
    assert result["occupied_rooms"] == 1
    assert result["count"] == 1


@pytest.mark.parametrize("value", [None, True, 999, "高新A或者高新B"])
def test_invalid_or_ambiguous_building_does_not_choose_arbitrarily(value):
    assert resolve_building(value) is None


def test_event_creation_keeps_one_hour_default():
    assert time_parser.parse_event_time_range("今天10:00", reference_date=date(2026, 10, 29)) == (
        datetime(2026, 10, 29, 10), datetime(2026, 10, 29, 11))


def test_explicit_all_day_includes_night_occupancy(monkeypatch, reference_day):
    _catalog(monkeypatch, "23:00", "24:00")
    result = course_tools.find_empty_room.invoke({"building": "高新B", "time_desc": "今天全天都空"})
    assert result["source"] == "real"
    assert result["time"] == "全天(00:00-24:00)"
    assert result["count"] == 0
    assert result["occupied_rooms"] == 2


@pytest.mark.parametrize("minute", [55, 56])
def test_current_time_after_teaching_hours_explains_cutoff_without_querying(monkeypatch, minute):
    monkeypatch.setattr(time_parser, "semester_now", lambda: datetime(2026, 10, 29, 21, minute))
    monkeypatch.setattr(course_tools, "_catalog", lambda: pytest.fail("expired window must not reach school"))
    result = course_tools.find_empty_room.invoke({"building": "高新B", "time_desc": "现在"})
    assert result["error_code"] == "INVALID_TIME_RANGE"
    assert "21:55" in result["message"]
    assert result["empty_rooms"] == []
