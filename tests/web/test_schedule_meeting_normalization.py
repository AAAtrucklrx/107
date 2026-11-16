"""Synthetic co-taught lab regressions; never load real school records."""
from copy import deepcopy
from datetime import date
from types import SimpleNamespace

import pytest

from tools import course_tools as ct, schedule_tools as st
from xiaowo_web.academic.service import AcademicService


def lesson(text=None, *, identity=501, code="SYN-LESSON"):
    return {"id": identity, "code": code, "course": {"code": "SYN-COURSE", "nameZh": "合成实验", "credits": 2},
            "teacherAssignmentList": [{"person": {"nameZh": "教师甲"}}, {"person": {"nameZh": "教师乙"}}],
            "scheduleGroupStr": text or "6~14周 合成教室 :4(6,7,8,9) 教师甲\n6~14周 合成教室 :4(6,7,8,9) 教师乙"}


def fetch(monkeypatch, *lessons):
    monkeypatch.setattr(ct, "_OFFLINE", False)
    return ct._fetch_real_schedule_uncached(SimpleNamespace(get_course_table=lambda _: {"lessons": list(lessons)}), 701)


def test_co_taught_lab_has_one_meeting_and_all_teachers(monkeypatch):
    rows = fetch(monkeypatch, lesson())
    assert len(rows) == 1
    assert rows[0]["lesson_id"] == "501"
    assert rows[0]["lesson_code"] == "SYN-LESSON"
    assert len(rows[0]["meetings"]) == 1
    assert rows[0]["meetings"][0]["teachers"] == ["教师甲", "教师乙"]
    result = AcademicService._structured_schedule(rows)
    assert len(result["courses"][0]["meetings"]) == 1


def test_same_course_different_lessons_remain_distinct_with_unique_meeting_ids(monkeypatch):
    rows = fetch(monkeypatch, lesson(identity=501), lesson(identity=502, code="SYN-OTHER"))
    result = AcademicService._structured_schedule(rows)
    assert len(result["courses"]) == 2
    ids = [meeting["meeting_id"] for row in result["courses"] for meeting in row["meetings"]]
    assert len(ids) == len(set(ids)) == 2


@pytest.mark.parametrize("other", ["7~14周 合成教室 :4(6,7,8,9) 教师乙", "6~14周 另一教室 :4(6,7,8,9) 教师乙", "6~14周 合成教室 :4(8,9) 教师乙"])
def test_distinct_week_room_or_time_is_not_merged(monkeypatch, other):
    rows = fetch(monkeypatch, lesson("6~14周 合成教室 :4(6,7,8,9) 教师甲\n" + other))
    assert len(rows[0]["meetings"]) == 2


def test_explicit_clock_lab_does_not_disappear(monkeypatch):
    rows = fetch(monkeypatch, lesson("6~14周 合成教室 :4(19:00~19:30) 教师甲"))
    result = AcademicService._structured_schedule(rows)
    assert len(result["courses"]) == 1
    meeting = result["courses"][0]["meetings"][0]
    assert (meeting["start_time"], meeting["end_time"]) == ("19:00", "19:30")


def test_old_cache_co_taught_meetings_are_normalized_without_mutation():
    meeting = {"weekday": 4, "week_numbers": [6, 7, 8, 9], "periods": [6, 7], "location": "合成教室"}
    rows = [{"course_code": "SYN-LEGACY", "course_name": "合成旧缓存", "teacher": "甲,乙", "meetings": [dict(meeting), dict(meeting)]}]
    original = deepcopy(rows)
    result = AcademicService._structured_schedule(rows)
    assert len(result["courses"][0]["meetings"]) == 1
    assert rows == original


def test_schedule_fallback_keeps_meeting_rooms_and_true_source_timestamp(monkeypatch):
    rows = fetch(monkeypatch, lesson("1~18周 教室A :1(1,2) 甲;1~18周 教室B :3(6,7) 乙"))
    monkeypatch.setattr(ct, "_is_locked", lambda _: False)
    monkeypatch.setattr(ct, "_cas", lambda: None)
    monkeypatch.setattr(ct, "_local_courses_current_semester", lambda _: {
        "courses": rows, "source": "course_cache", "semester": "合成学期", "message": "",
        "fetched_at": "2026-10-20T00:00:00Z", "expires_at": "2026-10-21T00:00:00Z", "stale": True})
    result = ct.query_schedule.invoke({"student_id": "SYNTHETIC"})
    assert [m["location"] for m in result["courses"][0]["meetings"]] == ["教室A", "教室B"]
    assert result["fetched_at"] == "2026-10-20T00:00:00Z" and result["stale"] is True


def test_daily_query_projects_only_matching_meeting(monkeypatch):
    rows = fetch(monkeypatch, lesson("1~18周 教室A :1(1,2) 甲;1~18周 教室B :3(6,7) 乙"))
    monkeypatch.setattr(ct, "_is_locked", lambda _: False)
    monkeypatch.setattr(ct, "_cas", lambda: object())
    monkeypatch.setattr(ct, "_get_current_semester_id", lambda: 701)
    monkeypatch.setattr(ct, "_fetch_real_schedule", lambda *_: rows)
    result = ct.query_daily_schedule.invoke({"student_id": "SYNTHETIC", "date": "2026-10-26"})
    assert len(result["courses"]) == 1
    course = result["courses"][0]
    assert course["location"] == "教室A"
    assert course["start_time"] == "07:50"
    assert len(course["meetings"]) == 1


def test_week_agenda_deduplicates_coteaching_and_preserves_per_meeting_rooms(monkeypatch):
    rows = fetch(monkeypatch, lesson("1~18周 教室A :1(1,2) 甲;1~18周 教室A :1(1,2) 乙;1~18周 教室B :3(6,7) 乙"))
    result = st._week_courses_by_day("SYNTHETIC", date(2026, 10, 26), schedule={"courses": rows, "source": "real"})
    assert len(result[1]) == 1 and result[1][0]["location"] == "教室A"
    assert len(result[3]) == 1 and result[3][0]["location"] == "教室B"


def test_structured_schedule_consumes_school_sunday_calendar_and_twenty_weeks():
    calendar = {"semester_start": "2026-08-30", "total_weeks": 20, "week_start_day": 0,
                "week_dates": {"9": {"7": "2026-10-25", "1": "2026-10-26"}}, "calendar_source": "jw"}
    result = AcademicService._structured_schedule([], calendar=calendar)
    assert result["semester_start"] == "2026-08-30" and result["total_weeks"] == 20
    assert result["week_start_day"] == 0 and result["week_dates"] == calendar["week_dates"]


def test_verified_structured_school_activities_override_teacher_summary(monkeypatch):
    activity = {"lessonId": 501, "lessonCode": "SYN-LESSON", "courseCode": "SYN-COURSE", "courseName": "合成实验", "credits": 2,
                "weekday": 6, "weeksArray": [9], "startUnit": 3, "endUnit": 5,
                "startDate": "09:45", "endDate": "12:10", "teachers": ["甲", "乙"], "room": "合成新教室", "customPlace": None}
    monkeypatch.setattr(ct, "_OFFLINE", False)
    client = SimpleNamespace(get_course_table=lambda _: {"lessons": [lesson()]},
                             get_course_table_details=lambda _: {"studentTableVm": {"activities": [activity]}})
    rows = ct._fetch_real_schedule_uncached(client, 701)
    assert len(rows) == 1 and len(rows[0]["meetings"]) == 1
    meeting = rows[0]["meetings"][0]
    assert meeting["weekday"] == 6 and meeting["week_numbers"] == [9]
    assert meeting["location"] == "合成新教室" and meeting["start_time"] == "09:45"
    assert rows[0]["schedule_precision"] == "structured"


def test_invalid_structured_payload_is_explicit_summary_fallback(monkeypatch):
    monkeypatch.setattr(ct, "_OFFLINE", False)
    rows = ct._fetch_real_schedule_uncached(SimpleNamespace(get_course_table=lambda _: {"lessons": [lesson()]},
                 get_course_table_details=lambda _: {"studentTableVm": {"activities": [{}]}}), 701)
    assert rows[0]["schedule_precision"] == "summary"


def test_official_semester_metadata_derives_twenty_sunday_weeks():
    from utils.schedule_normalize import calendar_from_school
    result = calendar_from_school({"startDate": "2026-08-30", "endDate": "2027-01-15", "weekStartOnSunday": True})
    assert result["semester_start"] == "2026-08-30" and result["total_weeks"] == 20
    assert result["week_start_day"] == 0


def test_daily_school_sunday_is_not_shifted_one_week(monkeypatch):
    rows = fetch(monkeypatch, lesson("9周 合成教室 :7(1,2) 甲"))
    client = SimpleNamespace(get_semester_calendar=lambda _: {"startDate": "2026-08-30", "endDate": "2027-01-15", "weekStartOnSunday": True})
    monkeypatch.setattr(ct, "_is_locked", lambda _: False)
    monkeypatch.setattr(ct, "_cas", lambda: client)
    monkeypatch.setattr(ct, "_get_current_semester_id", lambda: 701)
    monkeypatch.setattr(ct, "_fetch_real_schedule", lambda *_: rows)
    first = ct.query_daily_schedule.invoke({"student_id": "SYNTHETIC", "date": "2026-10-25"})
    next_week = ct.query_daily_schedule.invoke({"student_id": "SYNTHETIC", "date": "2026-11-01"})
    assert first["teaching_week"] == 9 and first["count"] == 1
    assert next_week["teaching_week"] == 10 and next_week["count"] == 0


def test_monday_agenda_handles_sunday_from_next_school_week(monkeypatch):
    rows = fetch(monkeypatch, lesson("10周 合成教室 :7(1,2) 甲"))
    calendar = {"semester_start": "2026-08-30", "total_weeks": 20, "week_start_day": 0, "calendar_source": "jw"}
    result = st._week_courses_by_day("SYNTHETIC", date(2026, 10, 26), schedule={"courses": rows, "source": "real", "calendar": calendar})
    assert len(result[7]) == 1


def test_school_date_map_is_preserved_through_rows_and_schedule(monkeypatch):
    metadata = {"startDate": "2026-08-30", "endDate": "2027-01-15", "weekStartOnSunday": True}
    table = {"lessons": [lesson()], "weekIndices": list(range(1, 21)),
             "oddWeekIndex2dayOfWeek2Date": {"9": {"7": "2026-10-25", "1": "2026-10-26"}}}
    client = SimpleNamespace(get_course_table=lambda _: table, get_semester_calendar=lambda _: metadata)
    monkeypatch.setattr(ct, "_OFFLINE", False)
    rows = ct._fetch_real_schedule_uncached(client, 701)
    monkeypatch.setattr(ct, "_is_locked", lambda _: False)
    monkeypatch.setattr(ct, "_cas", lambda: client)
    monkeypatch.setattr(ct, "_get_current_semester", lambda: {"id": 701, "nameZh": "2026年秋季学期"})
    monkeypatch.setattr(ct, "_fetch_real_schedule", lambda *_: rows)
    result = ct.query_schedule.invoke({"student_id": "SYNTHETIC"})
    assert result["calendar"]["week_dates"] == table["oddWeekIndex2dayOfWeek2Date"]
    assert result["calendar"]["total_weeks"] == 20


def test_calendar_import_uses_school_sunday_and_per_meeting_room(monkeypatch, tmp_path):
    import config
    from database.db_manager import DatabaseManager
    rows = fetch(monkeypatch, lesson("9周 教室A :7(1,2) 甲;9周 教室A :7(1,2) 乙;9周 教室B :1(6,7) 乙"))
    calendar = {"semester_start": "2026-08-30", "total_weeks": 20, "week_start_day": 0, "calendar_source": "jw"}
    monkeypatch.setattr(ct, "query_schedule", SimpleNamespace(invoke=lambda _: {"courses": rows, "calendar": calendar, "source": "real"}))
    db = DatabaseManager(tmp_path / "synthetic-import.db")
    db.init_schema(config.SCHEMA_PATH)
    monkeypatch.setattr(st, "_db", lambda: db)
    try:
        result = st.import_schedule.invoke({"student_id": "SYNTHETIC"})
        assert result["event_count"] == 2
        events = db.query("SELECT start_time,location FROM events ORDER BY start_time")
        assert [(event["start_time"], event["location"]) for event in events] == [
            ("2026-10-25T07:50:00", "教室A"), ("2026-10-26T14:00:00", "教室B")]
    finally:
        db.close()


def test_structured_contract_does_not_reuse_fresh_legacy_summary_cache(monkeypatch, tmp_path):
    from services.personal_resource_cache import PersonalResourceCache
    cache = PersonalResourceCache(tmp_path / "synthetic-cache.db", "synthetic-key")
    cache.put("SYNTHETIC", "legacy", "schedule", "701", [{"course_name": "旧摘要", "semester": "合成学期"}])
    monkeypatch.setattr("services.personal_resource_cache._CACHE", cache)
    monkeypatch.setattr(ct, "_fetch_real_schedule_uncached", lambda *_: [{"course_name": "新精确课表", "schedule_precision": "structured"}])
    rows = ct._fetch_real_schedule(SimpleNamespace(student_id="SYNTHETIC"), 701, "合成学期")
    assert rows[0]["course_name"] == "新精确课表"
    assert cache.get("SYNTHETIC", "legacy", "schedule", "701")["data"][0]["course_name"] == "旧摘要"


def test_structured_optional_fields_do_not_erase_course_metadata():
    from utils.schedule_normalize import courses_from_activities
    summaries = [{"lesson_id": "501", "lesson_code": "SYN-CLASS", "course_code": "SYN-COURSE", "credits": 2}]
    activity = {"lessonId": 501, "courseName": "合成课程", "weekday": 1, "weeksArray": [9],
                "startUnit": 1, "endUnit": 2, "startDate": "07:50", "endDate": "09:25", "teachers": [], "room": ""}
    row = courses_from_activities({"studentTableVm": {"activities": [activity]}}, summaries)[0]
    assert row["credits"] == 2 and row["course_code"] == "SYN-COURSE" and row["lesson_code"] == "SYN-CLASS"


@pytest.mark.parametrize("custom_place, expected", [("合成自定义实验室", "合成自定义实验室"), (None, "")])
def test_school_custom_place_with_null_room_is_valid_structured_data(custom_place, expected):
    from utils.schedule_normalize import courses_from_activities
    activity = {"lessonId": 501, "courseName": "合成实验", "weekday": 4, "weeksArray": [9],
                "startUnit": 6, "endUnit": 9, "startDate": "14:00", "endDate": "17:30",
                "teachers": ["合成教师"], "room": None, "customPlace": custom_place}
    rows = courses_from_activities({"studentTableVm": {"activities": [activity]}}, [])
    assert rows is not None
    assert rows[0]["schedule_precision"] == "structured"
    assert rows[0]["meetings"][0]["location"] == expected


def test_unknown_meeting_room_is_not_filled_from_another_meetings_room():
    from utils.schedule_normalize import courses_from_activities
    base = {"lessonId": 501, "courseName": "合成实验", "weeksArray": [9],
            "startUnit": 6, "endUnit": 9, "startDate": "14:00", "endDate": "17:30", "teachers": []}
    payload = {"studentTableVm": {"activities": [{**base, "weekday": 1, "room": "教室A"},
                                                {**base, "weekday": 4, "room": None, "customPlace": None}]}}
    rows = courses_from_activities(payload, [])
    result = AcademicService._structured_schedule(rows)
    assert [meeting["location"] for meeting in result["courses"][0]["meetings"]] == ["教室A", ""]


def test_last_partial_school_week_does_not_extend_past_official_end():
    from utils.schedule_normalize import calendar_from_school, calendar_context, week_for_date
    calendar = calendar_from_school({"startDate": "2026-08-30", "endDate": "2027-01-15", "weekStartOnSunday": True})
    context = calendar_context(calendar)
    assert context["semester_end"] == "2027-01-15"
    assert week_for_date(date(2027, 1, 15), context) == 20
    assert week_for_date(date(2027, 1, 16), context) is None


@pytest.mark.parametrize("tool_name", ["query_schedule", "query_daily_schedule"])
def test_explicit_deletion_during_schedule_refresh_propagates_cancellation(monkeypatch, tmp_path, tool_name):
    from services.personal_resource_cache import PersonalResourceCache, CacheInvalidated
    cache = PersonalResourceCache(tmp_path / "cancelled.db", "synthetic-key")
    monkeypatch.setattr("services.personal_resource_cache._CACHE", cache)
    client = SimpleNamespace(student_id="SYNTHETIC")
    monkeypatch.setattr(ct, "_is_locked", lambda _: False)
    monkeypatch.setattr(ct, "_cas", lambda: client)
    monkeypatch.setattr(ct, "_get_current_semester", lambda: {"id": 701, "nameZh": "合成学期"})
    def deleted(*_):
        cache.delete_owner("SYNTHETIC")
        return [{"course_name": "删除后不得返回的合成课"}]
    monkeypatch.setattr(ct, "_fetch_real_schedule_uncached", deleted)
    with pytest.raises(CacheInvalidated):
        getattr(ct, tool_name).invoke({"student_id": "SYNTHETIC"})


def test_explicit_deletion_during_semester_calendar_refresh_is_not_hidden(monkeypatch, tmp_path):
    from services.personal_resource_cache import PersonalResourceCache, CacheInvalidated
    cache = PersonalResourceCache(tmp_path / "calendar-cancelled.db", "synthetic-key")
    monkeypatch.setattr("services.personal_resource_cache._CACHE", cache)
    def deleted(_):
        cache.delete_owner("SYNTHETIC")
        return {"startDate": "2026-08-30", "endDate": "2027-01-15", "weekStartOnSunday": True}
    with pytest.raises(CacheInvalidated):
        ct._get_schedule_calendar(SimpleNamespace(student_id="SYNTHETIC", get_semester_calendar=deleted), 701)
