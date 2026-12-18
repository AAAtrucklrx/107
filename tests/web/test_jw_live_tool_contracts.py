"""Synthetic school contracts: no real identities, credentials or academic records."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from config import SCHEMA_PATH
from database.db_manager import DatabaseManager
from services.cas_client import CASClient
from services.jw_session import reset_client, set_client
from tools import course_tools

OWN = "TEST-JW-OWN"
DEMO = "TEST-DEMO"
CURRENT = 701
TERM = "2030年秋季学期"


def lesson():
    return {"code": "TEST-CLASS", "nameZh": "合成教学班", "credits": 2,
            "course": {"code": "TEST-COURSE", "nameZh": "合成课程", "credits": 2},
            "teacherAssignmentList": [{"person": {"nameZh": "合成教师"}}],
            "scheduleGroupStr": "1~16周 测试楼 :1(1,2)", "scheduleText": "合成时间"}


def personal_tree():
    return {"id": 51, "children": [{"id": 52, "type": {"nameZh": "合成必修模块"},
        "requireInfo": {"requiredCredits": 2}, "children": [], "planCourses": [
            {"course": {"code": "TEST-COURSE", "nameZh": "合成课程", "credits": 2},
             "compulsory": True, "readableTerms": ["1秋"]}]}], "planCourses": []}


@pytest.fixture
def school(monkeypatch, tmp_path):
    db = DatabaseManager(str(tmp_path / "school.db"))
    db.init_schema(SCHEMA_PATH)
    client = CASClient()
    client._student_id = OWN
    client._logged_in = True
    monkeypatch.setattr(course_tools, "_db", lambda: db)
    monkeypatch.setattr(course_tools, "_OFFLINE", False)
    monkeypatch.setattr(course_tools, "_DEMO_STUDENT_ID", DEMO)
    monkeypatch.setattr(client.session, "send", lambda *a, **kw: pytest.fail("unexpected network"))
    monkeypatch.setattr(client, "get_grade_semesters", lambda: [
        {"id": 9999, "nameZh": "2032年夏季学期", "current": False},
        {"id": CURRENT, "nameZh": TERM, "current": True},
    ])
    monkeypatch.setattr(client, "get_course_table", lambda sid: {"lessons": [lesson()]} if sid == CURRENT else {"error": "wrong test semester"})
    monkeypatch.setattr(client, "get_course_table_details", lambda _: {"error": "synthetic summary only"})
    monkeypatch.setattr(client, "get_semester_calendar", lambda _: {"error": "synthetic configured calendar"})
    monkeypatch.setattr(client, "get_course_selection", lambda sid: {"data": []})
    monkeypatch.setattr(client, "search_all_lessons", lambda sid: [lesson()] if sid == CURRENT else {"error": "wrong test semester"})
    monkeypatch.setattr(client, "get_exam_arrange", lambda: {"exams": [], "count": 0})
    monkeypatch.setattr(client, "get_program_modules", lambda module_id=None: {"children": [], "planCourses": []})
    monkeypatch.setattr(client, "get_my_program_tree", personal_tree)
    monkeypatch.setattr(course_tools, "_catalog", lambda: SimpleNamespace(
        get_current_semester=lambda: {"error": "unavailable"},
        get_semesters=lambda: {"error": "unavailable"},
    ))
    token = set_client(client)
    try:
        yield SimpleNamespace(client=client, db=db, monkeypatch=monkeypatch)
    finally:
        reset_client(token)
        client.session.close()
        db.close()


def test_jw_current_flag_beats_future_larger_id_and_unavailable_catalog(school):
    assert course_tools._get_current_semester_id() == CURRENT


@pytest.mark.parametrize("values", [
    [{"id": 702, "current": True}, {"id": 701, "current": True}],
    [{"id": 9999, "current": False}],
    [{"id": 0, "current": True}],
    [{"id": True, "current": True}],
    [{"id": "semester-name", "current": True}],
])
def test_unconfirmed_jw_current_semester_is_not_guessed(school, values):
    school.monkeypatch.setattr(school.client, "get_grade_semesters", lambda: values)
    school.monkeypatch.setattr(course_tools, "_catalog", lambda: SimpleNamespace(
        get_current_semester=lambda: {"id": 9999}))
    assert course_tools._get_current_semester_id() is None


@pytest.mark.parametrize("rows,expected", [
    ([{"id": 701, "nameZh": TERM}], 701),
    ([{"id": 701, "nameZh": TERM}, {"id": 702, "nameZh": TERM}], None),
    ([{"id": 701, "nameZh": "另一个学期"}], None),
    (None, None),
])
def test_teach_week_resolves_only_unique_school_semester(school, rows, expected):
    school.monkeypatch.setattr(school.client, "get_grade_semesters", lambda: rows)
    school.monkeypatch.setattr(school.client, "get_current_teach_week", lambda: {"currentSemester": TERM})
    school.monkeypatch.setattr(course_tools, "_catalog", lambda: pytest.fail("unexpected catalog lookup"))
    assert course_tools._get_current_semester_id() == expected


def test_no_school_session_keeps_public_catalog_semester(monkeypatch):
    token = set_client(None)
    monkeypatch.setattr(course_tools, "_cas", lambda: None)
    monkeypatch.setattr(course_tools, "_catalog", lambda: SimpleNamespace(
        get_current_semester=lambda: {"id": 803, "nameZh": "合成公共学期"}))
    try:
        assert course_tools._get_current_semester_id() == 803
    finally:
        reset_client(token)


def test_semester_list_uses_school_current_flag(school):
    result = course_tools.get_semester_list.invoke({})
    assert result["source"] == "real"
    assert result["current_semester"] == TERM
    assert [item["id"] for item in result["semesters"] if item["is_current"]] == [CURRENT]


def test_schedule_uses_jw_semester_and_saves_its_real_label(school):
    from services.personal_resource_cache import PersonalResourceCache
    cache = PersonalResourceCache(school.db.db_path, "synthetic-key")
    school.monkeypatch.setattr("services.personal_resource_cache._CACHE", cache)
    result = course_tools.query_schedule.invoke({"student_id": OWN})
    assert result["source"] == "real" and result["count"] == 1
    assert result["semester"] == TERM
    cached = cache.get(OWN, "legacy", "schedule_v2", str(CURRENT))["data"]
    assert [(row["semester"], row["course_code"]) for row in cached] == [(TERM, "TEST-COURSE")]
    assert school.db.query("SELECT semester FROM student_courses WHERE student_id=?", (OWN,)) == []


def test_empty_school_schedule_is_real_empty_not_fixture(school):
    school.monkeypatch.setattr(school.client, "get_course_table", lambda sid: {"lessons": []})
    result = course_tools.query_schedule.invoke({"student_id": OWN})
    assert result["source"] == "real" and result["courses"] == []


def test_selection_reads_actual_envelope_and_fields(school):
    school.monkeypatch.setattr(school.client, "get_course_selection", lambda sid: {"data": [{
        "courseCode": "TEST-SELECT", "courseName": "合成选课", "credits": 3,
        "teacherAssignmentList": [{"name": "合成教师"}],
        "dateTimePlacePersonText": "合成时间地点", "courseTakeStatus": "已选",
    }]})
    result = course_tools.query_course_selection.invoke({"student_id": OWN})
    assert result["source"] == "real" and result["count"] == 1
    assert result["selections"][0] == {
        "course_code": "TEST-SELECT", "course_name": "合成选课", "credits": 3,
        "teacher": "合成教师", "time": "合成时间地点", "status": "已选",
    }


def test_empty_selection_is_successful_empty_not_cached_courses(school):
    result = course_tools.query_course_selection.invoke({"student_id": OWN})
    assert result["source"] == "real" and result["selections"] == []


def test_all_lessons_uses_school_current_semester(school):
    result = course_tools.search_all_lessons.invoke({"student_id": OWN})
    assert result["source"] == "jw_lesson_search"
    assert result["count"] == 1 and result["total"] == 1


def test_exam_bool_property_reaches_personal_data(school):
    school.monkeypatch.setattr(school.client, "get_exam_arrange", lambda: {"exams": [{
        "lesson_code": "TEST-EXAM", "exam_type": "合成考试", "course_name": "合成课程",
        "datetime": "2030-12-01 09:00-11:00", "room": "合成考场", "building": "合成楼",
        "campus": "合成校区", "note": "",
    }], "count": 1})
    result = course_tools.query_exam.invoke({"student_id": OWN})
    assert result["source"] == "jw_personal" and result["count"] == 1
    assert result["exams"][0]["course_code"] == "TEST-EXAM"


def test_valid_empty_exam_is_not_upstream_failure(school):
    result = course_tools.query_exam.invoke({"student_id": OWN})
    assert result["source"] == "jw_personal" and result["exams"] == []


def test_program_uses_personal_tree_with_courses(school):
    result = course_tools.query_program.invoke({"student_id": OWN})
    assert result["source"] == "real"
    assert result["modules"][0]["name"] == "合成必修模块"
    assert result["modules"][0]["credits_required"] == 2
    assert result["modules"][0]["courses"][0]["name"] == "合成课程"


@pytest.mark.parametrize("tree", [{}, {"children": [], "planCourses": []}, {"error": "expired"}])
def test_empty_or_failed_personal_tree_is_never_real(school, tree):
    school.monkeypatch.setattr(school.client, "get_my_program_tree", lambda: tree)
    result = course_tools.query_program.invoke({"student_id": OWN})
    assert result["source"] != "real" and result["modules"] == []


@pytest.mark.parametrize("tool_name", ["query_schedule", "query_course_selection", "query_program", "query_grade", "calc_gpa", "query_exam"])
def test_other_student_is_rejected_before_any_personal_fetch(school, tool_name):
    def denied(*args, **kwargs):
        pytest.fail("cross-user request reached a personal school method")
    for name in ("get_grade_semesters", "get_course_table", "get_course_selection", "get_my_program_tree", "get_program_modules", "get_exam_arrange"):
        school.monkeypatch.setattr(school.client, name, denied)
    result = getattr(course_tools, tool_name).invoke({"student_id": "TEST-OTHER"})
    assert result["source"] == "locked"


@pytest.mark.parametrize("logged_in", [True, False])
def test_real_school_identity_never_reads_demo_fixture(school, logged_in):
    school.client._student_id = DEMO
    school.client._logged_in = logged_in
    school.monkeypatch.setattr(school.client, "get_grade_semesters", lambda: {"error": "expired"})
    school.monkeypatch.setattr(course_tools, "_demo_fixture_courses", lambda sid: [{
        "course_name": "禁止用于真实身份的合成演示", "course_code": "DEMO", "credits": 1}])
    result = course_tools.query_schedule.invoke({"student_id": DEMO})
    assert result["source"] != "demo_fixture"
    assert result["courses"] == []


def test_explicit_no_client_context_cannot_read_demo_records(school):
    school.db.execute("INSERT INTO student_courses (student_id,course_code,course_name,semester) VALUES (?,?,?,?)", (DEMO, "DEMO", "合成缓存", "2030年秋季学期"))
    token = set_client(None)
    try:
        result = course_tools.query_schedule.invoke({"student_id": DEMO})
        assert result["source"] == "locked" and result["courses"] == []
    finally:
        reset_client(token)


@pytest.mark.parametrize("payload", [{"lessons": [{}]}, {"lessons": [None]}, {}, {"error": "unavailable", "lessons": []}])
def test_malformed_schedule_does_not_masquerade_as_empty_real(school, payload):
    school.monkeypatch.setattr(school.client, "get_course_table", lambda sid: payload)
    result = course_tools.query_schedule.invoke({"student_id": OWN})
    assert result["source"] != "real" and result["courses"] == []


@pytest.mark.parametrize("payload", [{"data": [{}]}, {"data": [None]}, {}, {"error": "unavailable", "data": []}])
def test_malformed_selection_does_not_masquerade_as_empty_real(school, payload):
    school.monkeypatch.setattr(school.client, "get_course_selection", lambda sid: payload)
    result = course_tools.query_course_selection.invoke({"student_id": OWN})
    assert result["source"] != "real" and result["selections"] == []


def test_exam_page_without_known_table_is_not_confirmed_empty(school):
    school.monkeypatch.setattr(school.client, "get_exam_arrange", lambda: {"exams": [], "count": 0, "note": "无考试安排表格"})
    result = course_tools.query_exam.invoke({"student_id": OWN})
    assert result["source"] != "jw_personal"


def test_module_id_outside_personal_tree_never_reads_other_program(school):
    school.monkeypatch.setattr(school.client, "get_program_modules", lambda *args: pytest.fail("must not fetch arbitrary module"))
    result = course_tools.query_program.invoke({"student_id": OWN, "module_id": 99001})
    assert result["source"] != "real" and result["modules"] == []


def test_demo_context_preserves_explicit_fixture_source(monkeypatch, tmp_path):
    db = DatabaseManager(str(tmp_path / "demo.db"))
    db.init_schema(SCHEMA_PATH)
    db.execute("INSERT INTO student_courses (student_id,course_code,course_name,semester) VALUES (?,?,?,?)", (DEMO, "DEMO", "合成旧缓存", "1999年秋季学期"))
    monkeypatch.setattr(course_tools, "_DEMO_STUDENT_ID", DEMO)
    monkeypatch.setattr(course_tools, "_db", lambda: db)
    monkeypatch.setattr(course_tools, "_cas", lambda: None)
    monkeypatch.setattr(course_tools, "_demo_fixture_courses", lambda sid: [{"course_name": "合成演示", "course_code": "DEMO", "credits": 1}])
    try:
        result = course_tools.query_schedule.invoke({"student_id": DEMO})
        assert result["source"] == "demo_fixture" and result["count"] == 1
    finally:
        db.close()


def test_personal_failure_does_not_log_exception_payload(school, caplog):
    def fail(semester_id):
        raise RuntimeError("SECRET-ACADEMIC-PAYLOAD")
    school.monkeypatch.setattr(school.client, "get_course_selection", fail)
    result = course_tools.query_course_selection.invoke({"student_id": OWN})
    assert result["source"] != "real"
    assert "SECRET-ACADEMIC-PAYLOAD" not in caplog.text


def test_revoked_request_guard_blocks_cached_personal_data(school):
    from services.jw_session import set_access_guard, reset_access_guard
    from xiaowo_web.errors import ApiError

    school.db.execute("INSERT INTO student_courses (student_id,course_code,course_name,semester) VALUES (?,?,?,?)", (OWN, "CACHE", "合成缓存", course_tools._current_semester_zh()))
    def revoked():
        raise ApiError(401, "AUTH_REQUIRED", "synthetic revoked session")
    guard_token = set_access_guard(revoked)
    client_token = set_client(school.client)
    school.monkeypatch.setattr(school.client, "get_grade_semesters", lambda: {"error": "revoked"})
    try:
        result = course_tools.query_schedule.invoke({"student_id": OWN})
        assert result["source"] == "locked" and result["courses"] == []
    finally:
        reset_client(client_token)
        reset_access_guard(guard_token)


def test_lesson_envelope_keeps_school_total_and_marks_partial(school):
    school.monkeypatch.setattr(school.client, "search_all_lessons", lambda sid, **kw: {
        "data": [lesson()], "total": 120, "truncated": True, "matched_at_least": 1})
    result = course_tools.search_all_lessons.invoke({"student_id": OWN})
    assert result["source"] == "jw_lesson_search" and result["count"] == 1
    assert result["total"] == 120 and result["truncated"] is True
    assert result["matched_at_least"] == 1


def test_server_filtered_lessons_are_not_filtered_again_locally(school):
    def search(semester_id, *, keyword=None):
        assert semester_id == CURRENT and keyword == "服务端检索条件"
        return {"data": [lesson()], "total": None, "truncated": True, "matched_at_least": 1}
    school.monkeypatch.setattr(school.client, "search_all_lessons", search)
    result = course_tools.search_all_lessons.invoke({"student_id": OWN, "keyword": "服务端检索条件"})
    assert result["count"] == 1 and result["total"] is None
    assert result["truncated"] is True and result["matched_at_least"] == 1


def test_lesson_display_cap_marks_truncation_even_if_upstream_complete(school):
    school.monkeypatch.setattr(school.client, "search_all_lessons", lambda sid, **kw: {
        "data": [dict(lesson(), code=f"TEST-{n}") for n in range(35)],
        "total": 35, "truncated": False, "matched_at_least": 35})
    result = course_tools.search_all_lessons.invoke({"student_id": OWN})
    assert result["count"] == 30 and result["total"] == 35
    assert result["truncated"] is True and result["matched_at_least"] == 35


def test_lesson_partial_failure_does_not_return_data_as_success(school):
    school.monkeypatch.setattr(school.client, "search_all_lessons", lambda sid, **kw: {
        "error": "partial upstream failure", "code": "LESSON_UPSTREAM_ERROR", "data": [lesson()]})
    result = course_tools.search_all_lessons.invoke({"student_id": OWN})
    assert result["source"] != "jw_lesson_search" and result["lessons"] == []


def test_classroom_auth_required_is_distinct_from_upstream_outage(monkeypatch):
    monkeypatch.setattr(course_tools, "_catalog", lambda: SimpleNamespace(get_timetable=lambda day: {
        "error": "学校目录要求认证", "code": "CATALOG_AUTH_REQUIRED"}))
    result = course_tools.find_empty_room.invoke({"building": "三教", "time_desc": "明天下午"})
    assert result["error_code"] == "CATALOG_AUTH_REQUIRED"
    assert "登录" in result["message"]
    assert result["source"] == "fallback" and result["empty_rooms"] == []


def test_lesson_nested_teacher_and_course_type_are_preserved(school):
    entry = lesson()
    entry["courseType"] = {"nameZh": "合成课程类型"}
    school.monkeypatch.setattr(school.client, "search_all_lessons", lambda sid, **kw: {
        "data": [entry], "total": 1, "truncated": False, "matched_at_least": 1})
    result = course_tools.search_all_lessons.invoke({"student_id": OWN})
    assert result["lessons"][0]["teachers"] == ["合成教师"]
    assert result["lessons"][0]["course_type"] == "合成课程类型"
