"""Live lesson auth and activity cache provenance regressions; no real accounts/network."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from services.cas_client import CASClient
from services.young_client import YoungActivity, YoungService
from tools import activity_tools, course_tools


def test_all_lessons_uses_authenticated_cas_property(monkeypatch):
    """A real CASClient exposes a bool property, not a callable login method."""
    client = CASClient()
    client._logged_in = True
    client._student_id = "TEST-LESSON-AUDIT"
    monkeypatch.setattr(course_tools, "_cas", lambda: client)
    monkeypatch.setattr(course_tools, "_catalog", lambda: SimpleNamespace(
        get_current_semester=lambda: {"id": 461},
    ))

    def fetch_lessons(semester_id, *, keyword=None):
        assert keyword == "数学分析"
        if semester_id != 461:
            raise AssertionError("wrong semester")
        return [{
            "code": "MATH-TEST-01",
            "course": {"code": "MATH-TEST", "nameZh": "数学分析测试课", "credits": 4},
            "teacherAssignmentList": [{"name": "测试教师"}],
            "courseTypeName": "基础课",
            "scheduleText": "周二第1-2节",
            "openDepartment": {"nameZh": "测试学院"},
        }]

    monkeypatch.setattr(client, "search_all_lessons", fetch_lessons)
    result = course_tools.search_all_lessons.invoke({
        "student_id": "TEST-LESSON-AUDIT", "keyword": "数学分析",
    })
    assert result["source"] == "jw_lesson_search"
    assert result["count"] == 1
    assert result["lessons"] == [{
        "code": "MATH-TEST-01", "course_name": "数学分析测试课", "credits": 4,
        "course_type": "基础课", "teachers": ["测试教师"],
        "schedule": "周二第1-2节", "open_department": "测试学院",
    }]


@pytest.fixture
def activity_probe(monkeypatch):
    """Exercise the real per-account cache and query mapping, without school I/O."""
    from services.young_session import YoungSessionError
    clock, outcomes, calls = [1000.0], [], []
    client = SimpleNamespace(student_id="SYNTH-A", session=SimpleNamespace(), is_logged_in=True)
    class AccountProvider:
        activity_cache = {"ts": 0.0, "acts": None, "err": ""}
        detail_cache = {}
        def begin_query(self):
            pass
        def check_access(self):
            pass
        def fetch_enrolment_activities(self):
            calls.append(1)
            outcome = outcomes.pop(0)
            if outcome == "unavailable":
                raise YoungSessionError("YOUNG_UNAVAILABLE", "青春科大暂时不可用")
            return [YoungActivity(id="current-account", name=outcome, organizer="合成社团",
                start_time="2026-10-28 14:00", end_time="2026-10-28 16:00",
                apply_end="2026-10-28 12:00", place_info="合成场地")]
    provider = AccountProvider()
    monkeypatch.setattr("services.jw_session.current_client", lambda: client)
    monkeypatch.setattr("services.young_session.young_for_client", lambda current: provider)
    monkeypatch.setattr("services.service_container.ServiceContainer", lambda: SimpleNamespace(db=object()))
    monkeypatch.setattr("services.activity_recommender.FreeTimeMatcher.from_db", lambda *a: None)
    monkeypatch.setattr(activity_tools, "time", SimpleNamespace(time=lambda: clock[0], sleep=lambda _: None))
    monkeypatch.setattr(activity_tools, "semester_now", lambda: datetime(2026, 10, 27, 12))
    def forbidden(*args, **kwargs):
        raise AssertionError("current-account query must never use shared token/snapshot")
    monkeypatch.setattr(YoungService, "from_token", forbidden)
    monkeypatch.setattr(activity_tools, "_load_snapshot_activities", forbidden)
    return clock, outcomes, calls, provider


def _query_activity_name():
    result = activity_tools.query_activities.invoke({"limit": 3})
    assert result["count"] == 1 and result["scope"] == "account"
    return result, result["activities"][0]["name"]


def test_anonymous_activity_query_never_inherits_shared_snapshot(activity_probe, monkeypatch):
    _, outcomes, calls, _ = activity_probe
    outcomes.append("other-account")
    monkeypatch.setattr("services.jw_session.current_client", lambda: None)
    monkeypatch.setattr(activity_tools, "_cache", {"ts": 1000, "acts": [YoungActivity(name="private-other-account")], "err": ""})
    result = activity_tools.query_activities.invoke({})
    assert result["outcome"] == "auth_required" and result["scope"] == "account"
    assert calls == [] and "private-other-account" not in str(result)


def test_activity_current_account_cache_keeps_source_and_original_age(activity_probe):
    clock, outcomes, calls, _ = activity_probe
    outcomes.append("当前账号实时活动")
    first, name = _query_activity_name()
    clock[0] = 1100
    second, second_name = _query_activity_name()
    assert name == second_name == "当前账号实时活动"
    assert first["source"] == second["source"] and first["fetched_at"] == second["fetched_at"]
    assert calls == [1]


def test_expired_account_activity_cache_failure_is_not_shared_fallback(activity_probe):
    clock, outcomes, calls, _ = activity_probe
    outcomes.extend(["当前账号活动", "unavailable"])
    _query_activity_name()
    clock[0] += activity_tools._CACHE_TTL + 1
    result = activity_tools.query_activities.invoke({})
    assert result["outcome"] == "unavailable" and result["retryable"] is True
    assert result["fetched_at"] is None and not result.get("activities")
    assert calls == [1, 1]


def test_account_activity_failure_recovers_through_same_account_source(activity_probe):
    clock, outcomes, calls, _ = activity_probe
    outcomes.extend(["unavailable", "当前账号恢复活动"])
    failed = activity_tools.query_activities.invoke({})
    assert failed["outcome"] == "unavailable"
    clock[0] = 1100
    recovered, name = _query_activity_name()
    assert name == "当前账号恢复活动" and recovered["outcome"] == "ok"
    clock[0] = 1150
    cached, cached_name = _query_activity_name()
    assert cached_name == name and cached["fetched_at"] == recovered["fetched_at"]
    assert calls == [1, 1]


@pytest.mark.parametrize("upstream", [[], [{"error": "unavailable"}], "timeout"])
def test_semester_failure_does_not_claim_a_current_school_semester(monkeypatch, upstream):
    """Local configuration is reference only when the school cannot confirm terms."""
    import config

    monkeypatch.setattr(config, "SEMESTER", {"name": "2026-2027-1"})

    def fetch_semesters():
        if upstream == "timeout":
            raise TimeoutError("test timeout")
        return upstream

    monkeypatch.setattr(course_tools, "_catalog", lambda: SimpleNamespace(
        get_semesters=fetch_semesters,
    ))
    result = course_tools.get_semester_list.invoke({})
    assert result["source"] == "fallback"
    assert result["semesters"] == []
    assert result["current_semester"] == ""
    assert result["configured_semester"] == "2026年秋季学期"
    assert "仅供参考" in result["message"]


def test_semester_success_keeps_school_data(monkeypatch):
    from datetime import date

    monkeypatch.setattr(course_tools, "semester_today", lambda: date(2026, 10, 27))
    monkeypatch.setattr(course_tools, "_catalog", lambda: SimpleNamespace(
        get_semesters=lambda: [{
            "id": 461, "code": "20261", "nameZh": "2026年秋季学期",
            "start": "2026-08-31", "end": "2027-01-16", "isLast": False,
        }],
    ))
    result = course_tools.get_semester_list.invoke({})
    assert result["source"] == "real"
    assert result["current_semester"] == "2026年秋季学期"
    assert result["semesters"][0]["id"] == 461
    assert result["semesters"][0]["is_current"] is True
