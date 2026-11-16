"""Official transcript contracts; every record is synthetic and HTTP is stubbed."""
from __future__ import annotations

from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from services.cas_client import CASClient
from services.personal_resource_cache import PersonalResourceCache
from tools import course_tools
from xiaowo_web.academic.service import AcademicService

OWNER = "SYNTHETIC-GRADE-OWNER"
TERMS = [
    {"id": 701, "nameZh": "2030年秋季学期", "schoolYear": "2030-2031", "current": False},
    {"id": 702, "nameZh": "2031年春季学期", "schoolYear": "2030-2031", "current": True},
]


def score(**values):
    return {"courseNameCh": "合成课程", "courseCode": "SYNTH-101", "lessonCode": "SYNTH-101-A",
            "credits": 3, "score": 90, "scoreCh": "90", "gp": 4, "passed": True,
            "canSee": True, **values}


@pytest.fixture
def school(tmp_path, monkeypatch):
    cache = PersonalResourceCache(tmp_path / "synthetic.db", "synthetic-key")
    monkeypatch.setattr("services.personal_resource_cache._CACHE", cache)
    client = CASClient()
    client._logged_in = True
    client._student_id = OWNER
    client._xiaowo_connection_generation = "synthetic-connection"
    state = SimpleNamespace(client=client, cache=cache, calls=[], terms=deepcopy(TERMS),
        types=[{"id": 7, "nameZh": "合成主修成绩单"}, {"id": 1, "nameZh": "合成另一类型"}],
        rows=[score()], overview={"gpa": "3.812", "passedCredits": "7.5", "notPassedCredits": "3",
                                  "weightedScore": "87.625", "arithmeticScore": "88.125"}, failure=False)

    def get_json(path):
        state.calls.append(path)
        if state.failure:
            return {"error": "synthetic upstream unavailable"}
        if path.endswith("getSemesters"):
            return deepcopy(state.terms)
        if path.endswith("getGradeSheetTypes"):
            return deepcopy(state.types)
        if "/getGradeList?" in path:
            params = parse_qs(urlsplit(path).query)
            ids = [int(value) for value in params.get("semesterIds", [""])[0].split(",") if value]
            overview = deepcopy(state.overview)
            if ids == [701]:
                overview = {"gpa": "2.123", "passedCredits": 2, "notPassedCredits": 0,
                            "weightedScore": 72.5, "arithmeticScore": 72.5}
            return {"overview": overview,
                    "semesters": [{"id": str(ids[0]), "scores": deepcopy(state.rows)}] if ids else []}
        pytest.fail(f"unexpected synthetic endpoint: {path}")

    monkeypatch.setattr(client, "get_json", get_json)
    monkeypatch.setattr(client.session, "send", lambda *args, **kwargs: pytest.fail("network forbidden"))
    monkeypatch.setattr(course_tools, "_cas", lambda: client)
    monkeypatch.setattr(course_tools, "_is_locked", lambda sid: sid != OWNER)
    monkeypatch.setattr(course_tools, "_OFFLINE", False)
    monkeypatch.setattr("services.personal_resource_cache.connection_generation", lambda *_: "synthetic-connection")
    yield state
    client.session.close()


def query():
    return course_tools.query_grade.invoke({"student_id": OWNER})


def test_official_default_type_and_overview_override_any_local_arithmetic(school):
    result = course_tools.calc_gpa.invoke({"student_id": OWNER})
    assert result["gpa"] == 3.812
    assert result["completed_credits"] == 7.5
    assert result["failed_credits"] == 3
    assert result["total_credits"] == 10.5
    assert result["weighted_score"] == 87.625
    assert result["arithmetic_score"] == 88.125
    assert result["transcript"] == {"id": 7, "name": "合成主修成绩单"}
    assert any("trainTypeId=7" in path for path in school.calls)


def test_school_display_text_and_no_gpa_rows_are_preserved(school):
    school.rows = [score(scoreCh="通过", score=None, gp=None, credits=1),
                   score(courseCode="SYNTH-102", scoreCh="A", score="优秀", gp="4.0"),
                   score(courseCode="SYNTH-103", scoreCh="89.5", score="89.5", gp=None)]
    result = query()
    assert result["count"] == 3
    assert result["grade_contract_version"] == 2
    assert [(row["score_display"], row["score"], row["grade_point"]) for row in result["grades"]] == [
        ("通过", None, None), ("A", None, 4.0), ("89.5", 89.5, None)]
    assert result["grades"][0]["semester_id"] == 701
    assert result["grades"][0]["semester"] == "2030年秋季学期"
    assert result["grades"][0]["lesson_code"] == "SYNTH-101-A"
    assert result["grades"][0]["train_type_id"] == 7


def test_masked_and_ungraded_rows_do_not_expose_or_invent_marks(school):
    school.rows = [score(canSee=False, passed=None, score=88, scoreCh="88", gp=3.7),
                   score(courseCode="SYNTH-102", canSee=True, passed=None, score=None, scoreCh="", gp=None)]
    rows = query()["grades"]
    assert len(rows) == 2
    assert rows[0]["can_see"] is False
    assert rows[0]["score"] is None and rows[0]["score_display"] is None and rows[0]["grade_point"] is None
    assert rows[1]["score_display"] is None and rows[1]["passed"] is None


@pytest.mark.parametrize("overview", [{}, {"gpa": None, "passedCredits": "", "weightedScore": "--"}])
def test_missing_official_summary_is_unknown_never_recomputed(school, overview):
    school.overview = overview
    result = course_tools.calc_gpa.invoke({"student_id": OWNER})
    assert result["gpa"] is None
    assert result["completed_credits"] is None
    assert result["total_credits"] is None
    assert result["weighted_score"] is None
    assert result["details"]


def test_zero_official_values_are_preserved(school):
    school.overview = {"gpa": 0, "passedCredits": 0, "notPassedCredits": 0,
                       "weightedScore": 0, "arithmeticScore": 0}
    result = course_tools.calc_gpa.invoke({"student_id": OWNER})
    assert (result["gpa"], result["completed_credits"], result["weighted_score"]) == (0, 0, 0)


@pytest.mark.parametrize("semester", ["2030-2031-1", "2030年秋季学期", "701"])
def test_semester_gpa_uses_school_subset_summary(school, semester):
    course_tools.calc_gpa.invoke({"student_id": OWNER})
    result = course_tools.calc_gpa.invoke({"student_id": OWNER, "semester": semester})
    assert result["gpa"] == 2.123
    assert result["completed_credits"] == 2
    assert result["details"][0]["semester"] == "2030年秋季学期"
    assert any("semesterIds=701" in path and "701,702" not in path for path in school.calls)


def test_unknown_semester_is_not_reported_as_an_empty_success(school):
    result = course_tools.query_grade.invoke({"student_id": OWNER, "semester": "不存在的学期"})
    assert result["source"] == "unavailable"
    assert result["error_code"] == "GRADE_SEMESTER_UNKNOWN"
    assert not any("getGradeList" in path for path in school.calls)


def test_old_list_cache_cannot_restore_wrong_gpa_when_school_fails(school):
    school.cache.put(OWNER, "synthetic-connection", "grades", "all", [score(score=100, gp=4.3)])
    school.failure = True
    result = course_tools.calc_gpa.invoke({"student_id": OWNER})
    assert result["gpa"] is None
    assert result["details"] == []
    assert result["source"] == "unavailable"


def test_parallel_views_share_one_official_aggregate(school):
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda fn: fn.invoke({"student_id": OWNER}),
                                [course_tools.query_grade, course_tools.calc_gpa] * 3))
    assert all(result.get("source") in {"real", "personal_cache"} for result in results)
    assert sum("getGradeList" in path for path in school.calls) == 1
    assert sum("getGradeSheetTypes" in path for path in school.calls) == 1


def test_academic_summary_and_courses_publish_official_contract(school, monkeypatch):
    monkeypatch.setattr(course_tools, "query_schedule", SimpleNamespace(invoke=lambda _: {"courses": [{"credits": 2}], "source": "real"}))
    monkeypatch.setattr("xiaowo_web.academic.service._ensure_business_database", lambda: None)
    principal = SimpleNamespace(principal_id=OWNER, auth_mode="cas", is_authenticated=True,
                                profile={"id": OWNER, "major": "合成专业", "grade": "2030级"})
    service = AcademicService()
    overview = service.overview(principal)
    courses = service.courses(principal)
    assert overview["grade_contract_version"] == courses["grade_contract_version"] == 2
    assert overview["metrics"] == {"gpa": 3.812, "completed_credits": 7.5, "total_credits": 10.5,
        "failed_credits": 3.0, "weighted_score": 87.625, "arithmetic_score": 88.125,
        "current_credits": 2.0, "grade_count": 1}
    assert overview["transcript"] == courses["transcript"] == {"id": 7, "name": "合成主修成绩单"}
    assert sum("getGradeList" in path for path in school.calls) == 1


def test_login_probe_grade_request_keeps_legacy_signature_without_type_lookup(school):
    school.client.get_grades([701])
    assert school.calls == ["/for-std/grade/sheet/getGradeList?trainTypeId=1&semesterIds=701"]


@pytest.mark.parametrize("invalid", ["missing", "logged_out", "wrong_owner", "revoked"])
def test_cached_formal_transcript_requires_live_same_account_authorization(school, monkeypatch, invalid):
    from services.grade_sheet import read_cached_sheet
    query()
    if invalid == "missing":
        monkeypatch.setattr("services.jw_session.current_client", lambda: None)
        client = None
    else:
        client = school.client
        if invalid == "logged_out":
            client._logged_in = False
        elif invalid == "wrong_owner":
            client._student_id = "SYNTHETIC-OTHER"
        else:
            def revoked():
                raise RuntimeError("synthetic revoked session")
            client.session._xiaowo_access_guard = revoked
    assert read_cached_sheet(OWNER, client=client) is None


def test_settings_refresh_failure_keeps_transcript_stale_even_if_marks_load(school, monkeypatch):
    from services.personal_resource_cache import refresh_resources
    first = query()
    get_json = school.client.get_json
    monkeypatch.setattr(school.client, "get_json", lambda path: {"error": "unavailable"}
                        if path.endswith("getGradeSheetTypes") else get_json(path))
    with refresh_resources(True):
        refreshed = query()
    assert refreshed["overview"] == first["overview"]
    assert refreshed["source"] == "fallback"
    assert refreshed["stale"] is True
    assert refreshed["message"]


def principal():
    return SimpleNamespace(principal_id=OWNER, auth_mode="cas", is_authenticated=True,
                           profile={"id": OWNER, "major": "合成专业", "grade": "2030级"})


def test_program_progress_uses_only_confirmed_visible_passes(school, monkeypatch):
    from services.jw_session import set_client, reset_client
    from services.service_container import ServiceContainer
    names = ["合成已通过", "合成未通过", "合成未出分", "合成待评教"]
    school.rows = [score(courseNameCh=names[0], scoreCh="通过", score=None, gp=None, passed=True),
                   score(courseNameCh=names[1], scoreCh="50", score=50, gp=0, passed=False),
                   score(courseNameCh=names[2], scoreCh="", score=None, gp=None, passed=None),
                   score(courseNameCh=names[3], scoreCh="90", score=90, gp=4, canSee=False, passed=True)]
    tree = {"id": 77, "children": [{"type": {"nameZh": "合成必修"}, "planCourses": [
        {"course": {"code": f"SYNTH-{index}", "nameZh": name, "credits": 3}, "compulsory": True}
        for index, name in enumerate(names)]}]}
    monkeypatch.setattr(school.client, "get_my_program_tree", lambda: tree)
    monkeypatch.setattr(ServiceContainer, "has_cas", lambda _: True)
    monkeypatch.setattr("xiaowo_web.academic.service._ensure_business_database", lambda: None)
    monkeypatch.setattr(course_tools, "query_schedule", SimpleNamespace(invoke=lambda _: {"courses": [], "source": "real"}))
    token = set_client(school.client)
    try:
        result = AcademicService()._program_uncached(principal())
    finally:
        reset_client(token)
    assert result["grade_contract_version"] == 2
    assert result["progress"]["required_taken"] == 1
    assert result["progress"]["credits_taken"] == 3
    assert [row["name"] for row in result["progress"]["required_taken_list"]] == [names[0]]


def test_program_refresh_failure_keeps_original_source_and_capture_time(school, monkeypatch):
    from services.personal_resource_cache import refresh_resources
    service = AcademicService()
    result = {"grade_contract_version": 2, "program": {"personal": True, "source": "personal"},
              "progress": {"required_taken": 1}, "source": {"kind": "personal", "label": "个人培养方案", "stale": False},
              "banner": None, "limitations": []}
    monkeypatch.setattr(service, "_program_uncached", lambda _: deepcopy(result))
    first = service.program(principal())
    def unavailable(_):
        raise RuntimeError("synthetic school unavailable")
    monkeypatch.setattr(service, "_program_uncached", unavailable)
    with refresh_resources(True):
        second = service.program(principal())
    assert second["fetched_at"] == first["fetched_at"]
    assert second["source"]["kind"] == "personal"
    assert second["source"]["stale"] is True
    assert second["limitations"]


def test_program_does_not_reuse_old_grade_derived_progress_cache(school, monkeypatch):
    service = AcademicService()
    school.cache.put(OWNER, "synthetic-connection", "program", "all", {"progress": {"required_taken": 99}})
    monkeypatch.setattr(service, "_program_uncached", lambda _: {"grade_contract_version": 2,
        "progress": {"required_taken": 1}, "source": {"kind": "personal"}, "limitations": []})
    assert service.program(principal())["progress"]["required_taken"] == 1
