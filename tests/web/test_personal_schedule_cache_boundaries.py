"""Current school schedules must not merge old semesters or imported fixtures."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

import config
from database.db_manager import DatabaseManager
from services.cas_client import CASClient
from services.jw_session import reset_client, set_client
from tools import course_tools, schedule_tools, selection_tools

OWN = "SYNTHETIC-OWN"
TERM = "2030年秋季学期"
MONDAY = date(2030, 9, 2)
TARGET = (MONDAY + timedelta(weeks=2)).isoformat()


@pytest.fixture
def school(monkeypatch, tmp_path):
    db = DatabaseManager(str(tmp_path / "isolated.db"))
    db.init_schema(config.SCHEMA_PATH)
    monkeypatch.setattr(config, "SEMESTER", {"name": "2030-2031-1", "start_date": MONDAY.isoformat(), "total_weeks": 18})
    for module in (course_tools, schedule_tools, selection_tools):
        monkeypatch.setattr(module, "_db", lambda: db)
    client = CASClient()
    client._logged_in = True
    client._student_id = OWN
    calls = []
    monkeypatch.setattr(client.session, "send", lambda *a, **k: pytest.fail("unexpected network"))
    monkeypatch.setattr(client, "get_grade_semesters", lambda: [{"id": 701, "nameZh": TERM, "current": True}])
    monkeypatch.setattr(client, "get_course_table_details", lambda _: {"error": "synthetic summary only"})
    monkeypatch.setattr(client, "get_semester_calendar", lambda _: {"error": "synthetic configured calendar"})
    payload = {"lessons": [{"course": {"code": "SYN-CURRENT", "nameZh": "合成当期课", "credits": 2},
                            "scheduleGroupStr": "1~18周 合成教室 :1(1,2)"}]}
    def table(semester_id):
        assert semester_id == 701
        calls.append(semester_id)
        return payload
    monkeypatch.setattr(client, "get_course_table", table)
    monkeypatch.setattr(course_tools, "_OFFLINE", False)
    for name, term in (("合成旧学期课", "2030年春季学期"), ("合成旧缓存课", TERM)):
        db.execute("INSERT INTO student_courses (student_id, course_code, course_name, credits, time, semester) VALUES (?, ?, ?, ?, ?, ?)",
                   (OWN, name, name, 30, "周一 1~18周 第1,2节", term))
    token = set_client(client)
    try:
        yield SimpleNamespace(db=db, client=client, payload=payload, calls=calls, monkeypatch=monkeypatch)
    finally:
        reset_client(token)
        client.session.close()
        db.close()


def event(db, title, *, source="manual", recurring=0, day=TARGET, event_type="custom"):
    return db.execute("""INSERT INTO events
        (student_id,title,event_type,start_time,end_time,location,is_recurring,source)
        VALUES (?,?,?,?,?,?,?,?)""",
        (OWN, title, event_type, day + "T14:00:00", day + "T15:00:00", "合成地点", recurring, source))


@pytest.mark.parametrize("tool_name", ["check_course_conflict", "evaluate_selection_pressure"])
def test_selection_statistics_use_only_verified_current_schedule(school, tool_name):
    result = getattr(selection_tools, tool_name).invoke({"student_id": OWN})
    assert result["source"] == "real"
    if tool_name == "check_course_conflict":
        assert result["total"] == 1 and result["conflict_count"] == 0
        assert [row["course_name"] for row in result["courses"]] == ["合成当期课"]
    else:
        assert result["current"]["course_count"] == 1
        assert result["current"]["total_credits"] == 2
    assert len(school.calls) == 1


@pytest.mark.parametrize("tool_name", ["get_day_view", "get_week_view"])
def test_agenda_replaces_imported_courses_but_keeps_manual_events(school, tool_name):
    event(school.db, "合成旧循环导入", source="schedule_import", recurring=1, day="2030-03-04", event_type="course")
    event(school.db, "合成已变更导入", source="schedule_import", event_type="course")
    event(school.db, "合成手动约会")
    event(school.db, "合成每周手动事项", recurring=1, day="2030-03-04")
    arg = {"date_str": TARGET} if tool_name == "get_day_view" else {"start_date": TARGET}
    result = getattr(schedule_tools, tool_name).invoke({"student_id": OWN, **arg})
    events = result["events"] if tool_name == "get_day_view" else result["daily"]["周一"]["events"]
    assert {row["title"] for row in events} == {"合成当期课", "合成手动约会", "合成每周手动事项"}
    assert result["source"] == "real"
    assert len(school.calls) == 1, "A week must fetch one school schedule, not seven."
    assert school.db.query_one("SELECT COUNT(*) AS n FROM events")["n"] == 4


def test_confirmed_empty_current_schedule_removes_only_imported_projection(school):
    school.payload["lessons"] = []
    event(school.db, "合成旧导入", source="schedule_import", recurring=1, event_type="course")
    event(school.db, "合成手动课", event_type="course")
    result = schedule_tools.get_day_view.invoke({"student_id": OWN, "date_str": TARGET})
    assert result["source"] == "real"
    assert [row["title"] for row in result["events"]] == ["合成手动课"]
    assert school.db.query_one("SELECT COUNT(*) AS n FROM events")["n"] == 2


@pytest.mark.parametrize("tool_name", ["get_day_view", "get_week_view"])
def test_agenda_other_user_is_locked_before_data_access(school, tool_name):
    arg = {"date_str": TARGET} if tool_name == "get_day_view" else {"start_date": TARGET}
    result = getattr(schedule_tools, tool_name).invoke({"student_id": "SYNTHETIC-OTHER", **arg})
    assert result["source"] == "locked"
    assert not school.calls


def test_old_import_cannot_recur_forever_after_its_term(school):
    event(school.db, "合成旧无限课程", source="schedule_import", recurring=1, day="2030-03-04", event_type="course")
    event(school.db, "合成历史导入", source="schedule_import", day="2030-03-04", event_type="course")
    result = schedule_tools.get_day_view.invoke({"student_id": OWN, "date_str": "2030-03-04"})
    assert "合成历史导入" in [row["title"] for row in result["events"]]
    later = schedule_tools.get_day_view.invoke({"student_id": OWN, "date_str": "2031-03-03"})
    assert "合成旧无限课程" not in [row["title"] for row in later["events"]]


def test_selection_cache_fallback_keeps_current_term_and_source(school):
    from services.personal_resource_cache import PersonalResourceCache
    cache = PersonalResourceCache(school.db.db_path, "synthetic-key")
    school.monkeypatch.setattr("services.personal_resource_cache._CACHE", cache)
    cache.put(OWN, "legacy", "schedule", "701", [{"course_name": "合成已加密缓存课", "semester": TERM,
              "credits": 2, "time": "周一 1~18周 第1,2节"}])
    school.payload.clear()
    result = selection_tools.evaluate_selection_pressure.invoke({"student_id": OWN})
    assert result["source"] == "course_cache"
    assert result["current"]["course_count"] == 1


def test_stale_only_cache_does_not_report_zero_course_pressure(school):
    school.payload.clear()
    school.db.execute("DELETE FROM student_courses WHERE semester = ?", (TERM,))
    result = selection_tools.evaluate_selection_pressure.invoke({"student_id": OWN})
    assert result["source"] == "stale_cache"
    assert result["current"] is None
    assert result["message"]


def test_empty_school_schedule_is_confirmed_zero_pressure(school):
    school.payload["lessons"] = []
    result = selection_tools.evaluate_selection_pressure.invoke({"student_id": OWN})
    assert result["source"] == "real"
    assert result["current"]["course_count"] == 0
    assert result["current"]["total_credits"] == 0


@pytest.mark.parametrize("tool_name", ["get_day_view", "get_week_view"])
def test_revoked_session_cannot_read_manual_or_imported_cache(school, tool_name):
    event(school.db, "合成私有日程")
    def revoked():
        raise PermissionError("synthetic revoked")
    school.client.session._xiaowo_access_guard = revoked
    arg = {"date_str": TARGET} if tool_name == "get_day_view" else {"start_date": TARGET}
    result = getattr(schedule_tools, tool_name).invoke({"student_id": OWN, **arg})
    assert result["source"] == "locked"
    assert "合成私有日程" not in str(result)
    assert not school.calls


def test_current_import_is_not_reintroduced_when_course_week_has_ended(school):
    school.payload["lessons"][0]["scheduleGroupStr"] = "1~2周 合成教室 :1(1,2)"
    event(school.db, "合成当期课", source="schedule_import", event_type="course")
    result = schedule_tools.get_week_view.invoke({"student_id": OWN, "start_date": TARGET})
    assert result["source"] == "real"
    assert result["total_events"] == 0
    assert school.db.query_one("SELECT COUNT(*) AS n FROM events")["n"] == 1


def test_conflict_uses_live_class_and_manual_events_without_old_imports(school):
    event(school.db, "合成旧导入", source="schedule_import", event_type="course")
    at_class = schedule_tools.check_conflict.invoke({"student_id": OWN,
        "start_time": TARGET + "T08:00:00", "end_time": TARGET + "T08:30:00"})
    assert at_class["source"] == "real" and at_class["has_conflict"] is True
    assert [row["title"] for row in at_class["conflicts"]] == ["合成当期课"]
    without_old = schedule_tools.check_conflict.invoke({"student_id": OWN,
        "start_time": TARGET + "T14:15:00", "end_time": TARGET + "T14:30:00"})
    assert without_old["has_conflict"] is False
    event(school.db, "合成手动日程")
    manual = schedule_tools.check_conflict.invoke({"student_id": OWN,
        "start_time": TARGET + "T14:15:00", "end_time": TARGET + "T14:30:00"})
    assert [row["title"] for row in manual["conflicts"]] == ["合成手动日程"]


@pytest.mark.parametrize("tool_name", ["check_conflict", "add_event"])
@pytest.mark.parametrize("revoked", [False, True])
def test_conflict_and_add_event_reject_other_or_revoked_identity(school, tool_name, revoked):
    event(school.db, "合成已有日程")
    sid = OWN if revoked else "SYNTHETIC-OTHER"
    if revoked:
        def guard():
            raise PermissionError("synthetic revoked")
        school.client.session._xiaowo_access_guard = guard
    args = {"student_id": sid, "start_time": TARGET + "T14:15:00", "end_time": TARGET + "T14:30:00"}
    if tool_name == "add_event":
        args["title"] = "合成禁止写入"
    result = getattr(schedule_tools, tool_name).invoke(args)
    assert result["source"] == "locked"
    assert not result.get("success")
    assert "合成已有日程" not in str(result)
    assert school.db.query_one("SELECT COUNT(*) AS n FROM events")["n"] == 1
    assert not school.calls


def test_empty_school_timetable_does_not_resurrect_imported_conflict(school):
    school.payload["lessons"] = []
    event(school.db, "合成旧导入", source="schedule_import", event_type="course")
    result = schedule_tools.check_conflict.invoke({"student_id": OWN,
        "start_time": TARGET + "T14:15:00", "end_time": TARGET + "T14:30:00"})
    assert result["source"] == "real" and result["has_conflict"] is False


def test_authorized_add_event_checks_live_schedule_and_preserves_stored_events(school):
    event(school.db, "合成原有日程")
    result = schedule_tools.add_event.invoke({"student_id": OWN, "title": "合成新约会",
        "start_time": TARGET + "T08:00:00", "end_time": TARGET + "T08:30:00"})
    assert result["success"] is True and result["has_conflict"] is True
    assert [row["title"] for row in result["conflicts"]] == ["合成当期课"]
    assert school.db.query_one("SELECT COUNT(*) AS n FROM events")["n"] == 2


def test_course_projection_error_does_not_claim_free_week(school, monkeypatch):
    def invalid(*args):
        raise ValueError("synthetic-private-content")
    monkeypatch.setattr("utils.schedule_parse.parse_course_time", invalid)
    result = schedule_tools.get_week_view.invoke({"student_id": OWN, "start_date": TARGET})
    assert result["source"] in {"unavailable", "stale_cache"}
    assert result["free_days"] == []
    assert result["message"]
    assert "synthetic-private-content" not in str(result)


@pytest.mark.parametrize("overlap", [False, True])
def test_authorized_manual_write_survives_school_outage_with_incomplete_check(school, overlap):
    school.payload.clear()
    school.db.execute("DELETE FROM student_courses WHERE semester = ?", (TERM,))
    event(school.db, "合成已有手动日程")
    event(school.db, "合成不可依赖旧导入", source="schedule_import", event_type="course")
    hour = "14" if overlap else "16"
    result = schedule_tools.add_event.invoke({"student_id": OWN, "title": "合成离线手动记录",
        "start_time": TARGET + f"T{hour}:15:00", "end_time": TARGET + f"T{hour}:30:00"})
    assert result["success"] is True
    assert result["source"] == "stale_cache"
    assert result["course_check_complete"] is False
    assert result["has_conflict"] is (True if overlap else None)
    assert [row["title"] for row in result["conflicts"]] == (["合成已有手动日程"] if overlap else [])
    assert "未" in result["message"] and "课程" in result["message"]
    assert school.db.query_one("SELECT COUNT(*) AS n FROM events")["n"] == 3


@pytest.mark.parametrize("tool_name", ["check_conflict", "add_event"])
def test_anonymous_request_cannot_read_or_write_manual_events(school, tool_name):
    event(school.db, "合成本人记录")
    token = set_client(None)
    args = {"student_id": OWN, "start_time": TARGET + "T14:15:00", "end_time": TARGET + "T14:30:00"}
    if tool_name == "add_event":
        args["title"] = "合成不允许创建"
    try:
        result = getattr(schedule_tools, tool_name).invoke(args)
    finally:
        reset_client(token)
    assert result["source"] == "locked"
    assert not result.get("success")
    assert "合成本人记录" not in str(result)
    assert school.db.query_one("SELECT COUNT(*) AS n FROM events")["n"] == 1
    assert not school.calls


def test_expiry_during_school_fetch_blocks_manual_write(school, monkeypatch):
    def table(semester_id):
        assert semester_id == 701
        def revoked():
            raise PermissionError("synthetic revoked during school fetch")
        school.client.session._xiaowo_access_guard = revoked
        return school.payload
    monkeypatch.setattr(school.client, "get_course_table", table)
    result = schedule_tools.add_event.invoke({"student_id": OWN, "title": "合成不能写入",
        "start_time": TARGET + "T16:15:00", "end_time": TARGET + "T16:30:00"})
    assert result["success"] is False and result["source"] == "locked"
    assert school.db.query_one("SELECT COUNT(*) AS n FROM events")["n"] == 0


@pytest.mark.parametrize("tool_name", ["get_day_view", "get_week_view", "check_conflict"])
def test_dates_outside_current_term_do_not_claim_live_school_source(school, tool_name):
    outside = "2031-03-03"
    event(school.db, "合成学期外手动记录", day=outside)
    if tool_name == "get_day_view":
        args = {"date_str": outside}
    elif tool_name == "get_week_view":
        args = {"start_date": outside}
    else:
        args = {"start_time": outside + "T14:15:00", "end_time": outside + "T14:30:00"}
    result = getattr(schedule_tools, tool_name).invoke({"student_id": OWN, **args})
    assert result["source"] == "calendar"
    assert "合成学期外手动记录" in str(result)
    assert result["message"]
    if tool_name == "get_week_view":
        assert result["free_days"] == []
    elif tool_name == "check_conflict":
        assert result["has_conflict"] is True
        assert result["course_check_complete"] is False


@pytest.mark.parametrize("unknown_time", ["", "未确定排课"])
def test_missing_course_time_keeps_known_conflicts_but_cannot_confirm_free_time(school, unknown_time):
    school.payload["lessons"].append({"course": {"code": "SYN-UNKNOWN", "nameZh": "合成时间未定课程", "credits": 1},
                                      "scheduleGroupStr": unknown_time})
    unknown = schedule_tools.check_conflict.invoke({"student_id": OWN,
        "start_time": TARGET + "T16:15:00", "end_time": TARGET + "T16:30:00"})
    assert unknown["source"] == "real"
    assert unknown["has_conflict"] is None
    assert unknown["course_check_complete"] is False
    assert unknown["message"]
    known = schedule_tools.check_conflict.invoke({"student_id": OWN,
        "start_time": TARGET + "T08:00:00", "end_time": TARGET + "T08:30:00"})
    assert known["has_conflict"] is True
    assert known["course_check_complete"] is False
    assert [row["title"] for row in known["conflicts"]] == ["合成当期课"]
    week = schedule_tools.get_week_view.invoke({"student_id": OWN, "start_date": TARGET})
    assert week["source"] == "real" and week["free_days"] == []
    assert week["total_events"] == 1
    assert week["message"]
