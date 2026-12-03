"""Public room inventory + real occupancy intervals; synthetic records only."""
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tools import course_tools
from tools.api_client import CatalogAPI


def test_non_numbered_buildings_keep_official_names_in_results():
    from tools.api_client import building_short_name
    assert building_short_name(8) == '中校区综合体育馆'
    assert building_short_name(41) == '太湖路园区教学楼A楼'


def room(name, building=3):
    return {"code": name, "cn": name, "buildingCode": str(building), "seats": 80,
            "floor": 1, "roomTypeCode": "2", "enabled": True,
            "canBorrow": True, "arrangeSchedule": True}


def occupancy(name, start, end, building=3):
    return {"buildingCode": str(building), "classroomName": name, "start": start, "end": end}


def query(monkeypatch, rooms, records=(), *, time="2026-11-01下午", kind="lessons", building="三教"):
    payload = {"timetable": {k: [] for k in (
        "lessons", "tmpLessons", "roomOccupies", "exams", "makeupExams", "tmpExams")}}
    payload["timetable"][kind] = list(records)
    catalog = SimpleNamespace(
        get_classrooms=lambda: {"rooms": rooms, "version": "synthetic-v1", "retrieved_on": "2026-11-01",
                                "source_url": "https://catalog.ustc.edu.cn/query/classroom"},
        get_timetable=lambda day: payload)
    monkeypatch.setattr(course_tools, "_catalog", lambda: catalog)
    return course_tools.find_empty_room.invoke({"building": building, "time_desc": time})


def test_rooms_without_any_occupancy_are_included_using_independent_directory(monkeypatch):
    result = query(monkeypatch, [room("3A101"), room("3A102")], [occupancy("3A101", "14:00", "16:00")])
    assert result["count"] == 1
    assert [r["room"] for r in result["empty_rooms"]] == ["3A102"]
    assert result["total_rooms"] == 2
    assert result["inventory_version"] == "synthetic-v1"


def test_zero_records_with_valid_directory_means_no_scheduled_occupancy(monkeypatch):
    result = query(monkeypatch, [room("3A101"), room("3A102")])
    assert result["source"] == "real"
    assert result["count"] == 2
    assert result["occupied_rooms"] == 0


def test_more_than_ten_free_rooms_are_not_reported_as_only_ten(monkeypatch):
    rooms = [room(f"3A{101+n}") for n in range(20)]
    result = query(monkeypatch, rooms, [occupancy(r["cn"], "08:00", "09:00") for r in rooms])
    assert result["count"] == 20
    assert result["displayed_count"] == len(result["empty_rooms"]) == 20
    assert result["fully_free_count"] == 20


def test_all_day_overview_merges_overlaps_and_reports_actual_free_gaps(monkeypatch):
    result = query(monkeypatch, [room("3A101"), room("3A102")], [
        occupancy("3A101", "08:00", "09:00"), occupancy("3A101", "08:30", "10:00"),
        occupancy("3A101", "10:00", "12:00"), occupancy("3A101", "18:00", "23:00"),
    ], time="2026-11-01全天")
    assert result["mode"] == "day_overview"
    assert result["period_start"] == "07:50" and result["period_end"] == "21:55"
    assert result["count"] == 2 and result["fully_free_count"] == 1
    first = next(r for r in result["empty_rooms"] if r["room"] == "3A101")
    assert first["free_intervals"] == [{"start": "07:50", "end": "08:00"}, {"start": "12:00", "end": "18:00"}]
    assert first["free_slots"] == "07:50-08:00、12:00-18:00"
    assert first["fully_free"] is False


def test_range_query_requires_continuous_availability_not_just_a_gap(monkeypatch):
    result = query(monkeypatch, [room("3A101"), room("3A102")], [occupancy("3A101", "15:00", "16:00")])
    assert result["mode"] == "range"
    assert [r["room"] for r in result["empty_rooms"]] == ["3A102"]
    assert result["count"] == result["fully_free_count"] == 1


def test_adjacent_occupancy_boundary_is_not_overlap(monkeypatch):
    result = query(monkeypatch, [room("3A101")], [occupancy("3A101", "08:00", "14:00"), occupancy("3A101", "18:00", "20:00")])
    assert result["count"] == 1
    assert result["empty_rooms"][0]["free_slots"] == "14:00-18:00"


def test_official_midnight_sentinel_blocks_only_occupied_room(monkeypatch):
    result = query(monkeypatch, [room("5105", 5), room("5106", 5)],
                   [occupancy("5105", ":0", "23:59", 5)], kind="roomOccupies", building="五教")
    assert result["source"] == "real"
    assert result["count"] == 1 and result["occupied_rooms"] == 1
    assert result["unknown_count"] == 0
    assert [r["room"] for r in result["empty_rooms"]] == ["5106"]


@pytest.mark.parametrize("start,end", [("oops", "14:00"), ("14:00", "14:00"), ("18:00", "14:00"), ("1:0", "17:00")])
def test_malformed_time_excludes_that_room_without_invalidating_known_rooms(monkeypatch, start, end):
    result = query(monkeypatch, [room("3A101"), room("3A102")], [occupancy("3A101", start, end)])
    assert result["source"] == "real"
    assert result["unknown_count"] == 1 and result["unknown_rooms"] == ["3A101"]
    assert [r["room"] for r in result["empty_rooms"]] == ["3A102"]
    assert result["count"] == 1
    assert result["warnings"]


def test_unlocatable_target_occupancy_invalidates_building(monkeypatch):
    result = query(monkeypatch, [room("3A101")], [occupancy(None, "14:00", "16:00")])
    assert result["error_code"] == "CLASSROOM_INVALID_RESPONSE"
    assert result["empty_rooms"] == []


def test_missing_room_directory_is_not_replaced_by_occupancy_rows(monkeypatch):
    result = query(monkeypatch, [], [occupancy("3A101", "08:00", "09:00")])
    assert result["error_code"] == "CLASSROOM_INVENTORY_UNAVAILABLE"
    assert result["count"] == 0


def test_room_missing_from_directory_is_visible_as_uncertain_not_lost(monkeypatch):
    result = query(monkeypatch, [room("3A101")], [occupancy("3NEW", "15:00", "16:00")])
    assert result["count"] == 1
    assert result["unlisted_rooms"] == ["3NEW"]
    assert result["warnings"]


def test_only_official_admin_notices_are_ignored_with_evidence_count(monkeypatch):
    records = [
        {**occupancy("3B103", "00:00", "23:59"), "courseName": "使用前请登记申请"},
        {**occupancy("3A101", "14:00", "16:00"), "courseName": "课程项目申请交流会"},
        {**occupancy("3B102", "14:00", "16:00"), "courseName": "正常临时借用"},
    ]
    result = query(monkeypatch, [room("3B103"), room("3A101"), room("3B102")], records, kind="tmpLessons")
    assert [r["room"] for r in result["empty_rooms"]] == ["3B103"]
    assert result["ignored_notice_count"] == 1
    assert result["occupied_rooms"] == 2


def test_real_lesson_in_admin_notice_room_is_never_ignored(monkeypatch):
    result = query(monkeypatch, [room("3B103")], [
        {**occupancy("3B103", "14:00", "16:00"), "courseName": "申请写作课程"},
    ])
    assert result["count"] == 0
    assert result["ignored_notice_count"] == 0


def test_bundled_official_directory_makes_absent_rooms_queryable_without_network(monkeypatch):
    api = CatalogAPI()
    empty = {"timetable": {k: [] for k in (
        "lessons", "tmpLessons", "roomOccupies", "exams", "makeupExams", "tmpExams")}}
    monkeypatch.setattr(api, "get_timetable", lambda day: empty)
    monkeypatch.setattr(course_tools, "_catalog", lambda: api)
    result = course_tools.find_empty_room.invoke({"building": "二教", "time_desc": "2026-11-01下午"})
    assert result["source"] == "real"
    assert result["total_rooms"] == 54
    assert "2102" in [r["room"] for r in result["empty_rooms"]]
    assert result["inventory_version"]
    assert result["inventory_source_url"] == "https://catalog.ustc.edu.cn/query/classroom"


def test_day_overview_shows_long_useful_windows_before_short_breaks(monkeypatch):
    result = query(monkeypatch, [room("3A101"), room("3A102"), room("3A103"), room("3A104")], [
        occupancy("3A101", "08:00", "21:55"),  # only ten minutes free
        occupancy("3A103", "07:50", "14:00"),  # afternoon/evening free
        occupancy("3A104", "07:50", "14:00"),  # same window, room name breaks tie
    ], time="2026-11-01全天")
    assert [r["room"] for r in result["empty_rooms"]] == ["3A102", "3A103", "3A104", "3A101"]


@pytest.mark.parametrize("records,want", [([], "ok"), ([occupancy("3A101", "14:00", "18:00")], "empty")])
def test_explicit_success_outcome_keeps_school_tool_result_out_of_web_fallback(monkeypatch, records, want):
    result = query(monkeypatch, [room("3A101")], records)
    assert result["outcome"] == want


def test_partial_outcome_preserves_known_rooms_without_web_replacement(monkeypatch):
    result = query(monkeypatch, [room("3A101"), room("3A102")], [occupancy("3A101", "oops", "18:00")])
    assert result["outcome"] == "partial"


def test_unavailable_outcome_preserves_failure_without_web_replacement(monkeypatch):
    result = query(monkeypatch, [])
    assert result["outcome"] == "unavailable"


@pytest.mark.parametrize("text,building", [("2026-11-01 10:00", "三教"), ("2026-11-01下午", "未知楼")])
def test_unsupported_outcome_requests_clarification_without_web_replacement(monkeypatch, text, building):
    result = query(monkeypatch, [room("3A101")], time=text, building=building)
    assert result["outcome"] == "unsupported"


@pytest.fixture
def campus_catalog(monkeypatch):
    from utils import time_parser
    monkeypatch.setattr(time_parser, "semester_today", lambda: date(2026, 11, 1))
    timetable = {key: [] for key in ("lessons", "tmpLessons", "roomOccupies", "exams", "makeupExams", "tmpExams")}
    catalog = SimpleNamespace(get_timetable=Mock(return_value={"timetable": timetable}),
                              get_classrooms=Mock(return_value={"rooms": []}))
    monkeypatch.setattr(course_tools, "_catalog", lambda: catalog)
    return catalog, catalog.get_classrooms.return_value["rooms"], timetable


def test_room_number_infers_building_and_returns_complete_schedule(campus_catalog):
    catalog, rooms, timetable = campus_catalog
    rooms.extend([room("2502", 2), room("2503", 2), room("2504", 2), room("5101", 5)])
    for index, (key, title_field) in enumerate([
        ("lessons", "courseName"), ("tmpLessons", "courseName"), ("roomOccupies", "reason"),
        ("exams", "examName"), ("makeupExams", "courseName"), ("tmpExams", "examName"),
    ]):
        start, end = f"{9 + index:02}:00", f"{9 + index:02}:30"
        timetable[key].append({**occupancy("2502", start, end, 2), title_field: f"安排{index}",
                               "teachers": ["张老师", "李老师"]})
    timetable["lessons"].extend([occupancy("2504", "10:00", "11:00", 2),
                                 occupancy("2502", "22:00", "23:00", 2)])
    result = course_tools.find_empty_room.invoke({"building": "2502"})
    catalog.get_timetable.assert_called_once_with("2026-11-01")
    assert result["mode"] == "room_schedule" and result["outcome"] == "ok"
    assert result["target_room"] == {"room": "2502", "building": "二教", "building_code": 2,
                                     "seats": 80, "floor": 1, "room_type_code": "2"}
    assert result["fully_free"] is False
    assert [(row["kind"], row["title"], row["start"], row["end"]) for row in result["occupancies"]] == [
        (kind, f"安排{index}", f"{9 + index:02}:00", f"{9 + index:02}:30")
        for index, kind in enumerate(["课程", "临时排课", "借用", "考试", "补考", "临时考试"])
    ]
    assert result["occupancies"][0]["teachers"] == ["张老师", "李老师"]
    assert len(result["room_free_intervals"]) == 7
    assert result["room_free_intervals"][0] == {"start": "07:50", "end": "09:00"}
    assert result["room_free_intervals"][-1] == {"start": "14:30", "end": "21:55"}
    assert [row["room"] for row in result["empty_rooms"]] == ["2503"]


@pytest.mark.parametrize(("building", "target", "expected"), [
    ("2教 2502", "", "2502"), ("3教3A313", "", "3A313"),
    ("gt – a101", "", "GT-A101"), ("GT-A", "gt a101", "GT-A101"),
    ("太湖路A", "th a101", "TH-A101"), ("", "5101", "5101"),
    ("东区", "2502", "2502"),
])
def test_room_targets_match_exact_directory_identifiers(campus_catalog, building, target, expected):
    _, rooms, _ = campus_catalog
    rooms.extend([room("2502", 2), room("3A313"), room("GT-A101", 11),
                  room("TH-A101", 41), room("5101", 5)])
    result = course_tools.find_empty_room.invoke({"building": building, "room": target, "time_desc": "今天"})
    assert result["mode"] == "room_schedule"
    assert result["target_room"]["room"] == expected
    assert result["fully_free"] is True and result["empty_rooms"] == []


@pytest.mark.parametrize(("building", "target", "code"), [
    ("三教2502", "", "ROOM_BUILDING_MISMATCH"), ("三教", "2502", "ROOM_BUILDING_MISMATCH"),
    ("高新", "2502", "ROOM_BUILDING_MISMATCH"), ("GT-A1019", "", "UNKNOWN_ROOM"),
    ("101", "", "AMBIGUOUS_ROOM"), ("二教", "9999", "UNKNOWN_ROOM"),
])
def test_room_lookup_never_queries_wrong_or_ambiguous_target(campus_catalog, building, target, code):
    catalog, rooms, _ = campus_catalog
    rooms.extend([room("2502", 2), room("101", 2), room("101", 3), room("GT-A101", 11)])
    result = course_tools.find_empty_room.invoke({"building": building, "room": target})
    assert result["error_code"] == code and result["outcome"] == "unsupported"
    assert result["empty_rooms"] == []
    catalog.get_timetable.assert_not_called()


@pytest.mark.parametrize(("campus", "codes"), [
    ("东区", [1, 2, 5]), ("高新", [11, 12, 13, 22, 15, 16, 14]),
])
def test_campus_reads_each_source_once_and_summarizes_buildings(campus_catalog, campus, codes):
    catalog, rooms, timetable = campus_catalog
    for code in [*codes, 3]:
        rooms.extend(room(f"{code}R{index}", code) for index in range(7))
    timetable["lessons"].append(occupancy(f"{codes[0]}R0", "14:00", "16:00", codes[0]))
    result = course_tools.find_empty_room.invoke({"building": campus, "time_desc": "今天下午"})
    catalog.get_timetable.assert_called_once_with("2026-11-01")
    catalog.get_classrooms.assert_called_once()
    assert result["mode"] == "campus_overview"
    assert [(row["building_code"], row["total_rooms"], row["fully_free_count"])
            for row in result["building_summaries"]] == [(code, 7, 6 if index == 0 else 7)
                                                        for index, code in enumerate(codes)]
    assert result["count"] == 7 * len(codes) - 1
    assert result["displayed_count"] == len(result["empty_rooms"]) == 5 * len(codes)
    assert all(row["building"] and row["fully_free"] for row in result["empty_rooms"])


def test_partial_rooms_are_ranked_and_never_counted_as_fully_free(monkeypatch):
    result = query(monkeypatch, [room("3A101"), room("3A102"), room("3A103")], [
        occupancy("3A101", "15:00", "16:00"), occupancy("3A102", "14:00", "15:00"),
        occupancy("3A103", "14:40", "17:10"),
    ])
    assert result["count"] == result["fully_free_count"] == 0 and result["empty_rooms"] == []
    assert result["outcome"] == "empty"
    assert [(row["room"], row["longest_free_minutes"], row["fully_free"], row["free_slots"])
            for row in result["partial_rooms"]] == [
        ("3A102", 180, False, "15:00-18:00"), ("3A101", 120, False, "14:00-15:00、16:00-18:00"),
    ]


def test_incomplete_target_room_does_not_claim_free_intervals(campus_catalog):
    _, rooms, timetable = campus_catalog
    rooms.extend([room("2502", 2), room("2503", 2)])
    timetable["lessons"].append(occupancy("2502", "invalid", "16:00", 2))
    result = course_tools.find_empty_room.invoke({"building": "2502", "time_desc": "今天"})
    assert result["outcome"] == "partial" and result["fully_free"] is None
    assert result["room_free_intervals"] == []
    assert [row["room"] for row in result["empty_rooms"]] == ["2503"]


def test_campus_excludes_building_with_unlocatable_occupancy(campus_catalog):
    _, rooms, timetable = campus_catalog
    rooms.extend([room("1101", 1), room("2502", 2), room("5101", 5)])
    timetable["lessons"].append(occupancy(None, "14:00", "15:00", 2))
    result = course_tools.find_empty_room.invoke({"building": "东区", "time_desc": "今天下午"})
    assert result["outcome"] == "partial" and result["warnings"]
    assert [row["room"] for row in result["empty_rooms"]] == ["1101", "5101"]
    assert result["building_summaries"][1]["fully_free_count"] is None


def test_campus_never_claims_free_rooms_when_occupancy_collection_is_missing(campus_catalog):
    _, rooms, timetable = campus_catalog
    rooms.extend([room("1101", 1), room("2502", 2), room("5101", 5)])
    del timetable["tmpExams"]
    result = course_tools.find_empty_room.invoke({"building": "东区", "time_desc": "今天下午"})
    assert result["error_code"] == "CLASSROOM_INVALID_RESPONSE"
    assert result["outcome"] == "unavailable" and result["empty_rooms"] == []
