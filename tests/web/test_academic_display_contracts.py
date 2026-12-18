from types import SimpleNamespace

import pytest

from tools import course_tools
from tools.program_tools import get_my_program
from utils.schedule_normalize import normalize_courses
from xiaowo_web.academic.service import AcademicService
from xiaowo_web.auth.models import Principal


def elective(code):
    return {"course": {"code": code, "nameZh": code, "credits": 3}, "compulsory": False}


@pytest.mark.parametrize("required,expected", [(3, 3), (0, 0), (None, None), ("bad", None)])
def test_required_credits_are_school_quotas_not_elective_sum(required, expected):
    module = {"type": {"nameZh": "选修课"}, "requireInfo": {"requiredCredits": required},
              "planCourses": [elective("SYNTH-1"), elective("SYNTH-2")]}
    tree = {"type": {"nameZh": "合成专业完整方案"}, "requireInfo": {"requiredCredits": 12}, "children": [module]}
    result = get_my_program.invoke({"major": "合成专业", "personal_tree": tree})
    assert result["totalCredits"] == 12
    assert result["listed_credits"] == 6
    assert result["modules"] == [{"category": "选修课", "required_credits": expected,
                                   "listed_credits": 6, "course_count": 2}]
    assert get_my_program.invoke({"major": "合成专业", "personal_tree": [module]})["totalCredits"] is None


def test_demo_course_export_cannot_authorize_an_old_quota(monkeypatch):
    service = AcademicService()
    fixture = {"program": {"totalCredits": 900, "total_credits": 888,
                            "courses": [{"name": "合成选项", "credit": 3, "category": "合成模块"}],
                            "modules": [{"category": "合成模块", "required_credits": 900}]}}
    monkeypatch.setattr(service, "_load_demo", lambda: fixture)
    user = Principal("SYNTH", "demo", {"id": "SYNTH"}, False, "synthetic")
    result = service.program(user)["program"]
    assert result["totalCredits"] is None and result["listed_credits"] == 3
    assert result.get("total_credits") is None
    assert result["modules"][0]["required_credits"] is None


def test_partial_summary_uses_valid_rows_and_keeps_warning(monkeypatch):
    client = SimpleNamespace(get_course_table=lambda _: {"lessons": [{}, {"course": {"nameZh": "合成课", "code": "SYNTH"}}]},
                             get_semester_calendar=lambda _: None)
    monkeypatch.setattr(course_tools, "_OFFLINE", False)
    result = course_tools._fetch_real_schedule_uncached(client, 1)
    assert [c["course_name"] for c in result] == ["合成课"]
    assert "部分课程" in course_tools._schedule_precision_message(result)
    assert normalize_courses([{"time": "周一 08:00-09:00"}])[0]["meetings"][0]["week_numbers"] is None


@pytest.mark.parametrize("teachers", [None, [{"person": None}], [{"person": {"nameZh": []}}]])
def test_unknown_teacher_does_not_discard_sibling_lesson(monkeypatch, teachers):
    monkeypatch.setattr(course_tools, "_OFFLINE", False)
    client = SimpleNamespace(get_course_table=lambda _: {"lessons": [
        {"course": {"nameZh": "合成已知教师"}, "teacherAssignmentList": [{"person": {"nameZh": "合成教师"}}]},
        {"course": {"nameZh": "合成未知教师"}, "teacherAssignmentList": teachers},
    ]}, get_course_table_details=lambda _: None, get_semester_calendar=lambda _: None)
    rows = course_tools._fetch_real_schedule_uncached(client, 1)
    assert [(row["course_name"], row["teacher"]) for row in rows] == [("合成已知教师", "合成教师"), ("合成未知教师", "")]
