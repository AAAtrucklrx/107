"""Typed Young outcomes and request-bound source/privacy contracts."""
from types import SimpleNamespace

import pytest

from xiaowo_web.chat.runner import _tool_records, _tool_result_is_usable
from xiaowo_web.chat.privacy import is_personal_query
from xiaowo_web.evidence.privacy import sanitize_public_query
# Import before patching current_client: this service intentionally binds its
# request accessor at module import, which must never capture a test lambda.
import xiaowo_web.academic.young  # noqa: F401


@pytest.mark.parametrize("outcome,usable", [("ok", True), ("empty", True), ("partial", True),
    ("auth_required", False), ("unavailable", False), ("unsupported", False)])
def test_typed_result_usable_without_inventing_rows(outcome, usable):
    assert _tool_result_is_usable({"tool": "query_activities", "status": "done", "result": {
        "outcome": outcome, "activities": [], "count": 0, "complete": outcome == "empty"}}) is usable


def test_young_account_visible_list_is_not_a_public_source():
    records = _tool_records([{"tool": "query_activities", "status": "done", "result": {
        "outcome": "empty", "activities": [], "scope": "account", "source": "青春科大"}}])
    assert records and "personal" in records[0][0]["tags"]


@pytest.mark.parametrize("question", ["今天第二课堂学时还差多少", "我的五育学时", "我已报名的活动", "我的待参与活动"])
def test_young_personal_privacy(question):
    assert is_personal_query(question)


def test_public_grading_rule_numbers_and_generic_profile_words_are_not_pii():
    question = "2026级计算机科学与技术专业考试成绩60分算及格吗"
    assert sanitize_public_query(question, {"name": "测试", "major": "计算机科学与技术", "grade": "2026级"}).text == question


def test_personal_tools_expose_no_identity_parameter():
    from agents.tool_registry import _build_tool_registry
    registry = _build_tool_registry()
    for name in ("get_my_young_overview", "get_my_young_pending"):
        assert name in registry
        assert "student_id" not in registry[name].args


def test_recommendation_profile_uses_current_account_live_values(monkeypatch):
    from services import activity_profile as ap
    service = SimpleNamespace(begin_query=lambda: None,
        fetch_my_profile=lambda: {"username": "SYNTH-A", "periodVirtue": "2", "periodWork": None},
        fetch_my_labels=lambda: [{"name": "志愿服务"}])
    monkeypatch.setattr("services.jw_session.current_client", lambda: SimpleNamespace(student_id="SYNTH-A"))
    monkeypatch.setattr("services.young_session.young_for_client", lambda client: service)
    class ForbiddenLegacyDB:
        def __getattr__(self, name):
            raise AssertionError("profile must not read old preference/snapshot tables")
    profile = ap.get_profile(ForbiddenLegacyDB(), "SYNTH-A")
    assert profile["labels"] == [{"name": "志愿服务"}]
    assert profile["module_hours"] == {"德": 2.0}
    assert ap.get_profile(ForbiddenLegacyDB(), "SYNTH-B")["module_hours"] == {}


@pytest.mark.parametrize("section,status,rows,outcome", [
    ("pending_activities", "ok", [], "empty"),
    ("pending_activities", "unavailable", [], "partial"),
    ("pending_activities", "ok", [{"name": "合成活动"}], "ok"),
])
def test_personal_tool_preserves_empty_vs_partial(monkeypatch, section, status, rows, outcome):
    from tools import activity_tools as at
    monkeypatch.setattr(at, "_current_young_overview", lambda: {
        "pending_activities": rows, "sections": {section: {"status": status, "complete": status == "ok"}},
        "fetched_at": "2026-10-29T00:00:00Z"})
    result = at.get_my_young_pending.invoke({})
    assert result["outcome"] == outcome and result["scope"] == "account"
    assert result["complete"] is (status == "ok")
    assert "历史" in result["message"] or outcome != "ok"


def test_activity_query_never_records_recommendation_as_interest(monkeypatch):
    from tools import activity_tools as at
    called = []
    monkeypatch.setattr(at, "_fetch_enrolment_cached", lambda: ([], None))
    monkeypatch.setattr(at, "_enrich_places", lambda rows: rows)
    monkeypatch.setattr(at, "_activity_fetched_at", lambda: "2026-10-29")
    monkeypatch.setattr("services.activity_profile.record_interaction", lambda *a, **k: called.append(a))
    result = at.query_activities.invoke({"student_id": "SYNTH-A"})
    assert result["outcome"] == "empty" and not called


def test_implicit_recommendation_actions_never_create_legacy_tables():
    from services.activity_profile import record_interaction
    class ForbiddenDB:
        def __getattr__(self, name):
            raise AssertionError("implicit recommendation viewing must not persist")
    for action in ("shown", "asked"):
        record_interaction(ForbiddenDB(), "SYNTH-A", {"name": "合成活动"}, action)


def test_unknown_young_hours_are_not_zero_or_invented_deficit():
    from agents.qa.nodes import compose
    result = compose({"query": "今天第二课堂学时还差多少", "intent": "活动推荐", "llm_down": True, "tool_results": [{
        "tool": "get_my_young_overview", "status": "done", "result": {
            "outcome": "partial", "scope": "account", "profile": {"total_hours": None,
                "modules": [{"name": "德", "hours": 2}, {"name": "劳", "hours": None}]},
            "limitations": ["缺少适用认定要求，不能计算还差多少学时。"]}}]})
    assert "未知" in result["answer"]
    assert "不能计算" in result["answer"]
    assert "劳：0" not in result["answer"] and "还差0" not in result["answer"]


def test_verified_empty_pending_has_success_message_without_model():
    from agents.qa.nodes import compose
    result = compose({"query": "我已报名的活动", "llm_down": True, "tool_results": [{
        "tool": "get_my_young_pending", "status": "done", "result": {
            "outcome": "empty", "scope": "account", "activities": [], "count": 0}}]})
    assert "没有待参与" in result["answer"]
    assert "不代表全部" in result["answer"]


def test_young_cache_preserves_last_success_age_and_source(monkeypatch):
    from tools import activity_tools as at
    monkeypatch.setattr(at, "_current_young_overview", lambda: {
        "source": {"label": "青春科大 · 本人数据", "stale": True},
        "fetched_at": "2026-10-29T12:00:00Z", "pending_activities": [{"name": "合成活动"}],
        "sections": {"pending_activities": {"status": "unavailable", "complete": False,
                                             "fetched_at": "2026-10-29T10:00:00Z"}}})
    result = at.get_my_young_pending.invoke({})
    assert result["outcome"] == "partial"
    assert result["fetched_at"] == "2026-10-29T10:00:00Z"
    assert "缓存" in result["source"]


@pytest.mark.parametrize("intro", ["我是合成同学", "我叫合成同学", "我的姓名是合成同学", "姓名：合成同学"])
def test_explicit_self_identified_name_is_not_sent_in_public_query(intro):
    sanitized = sanitize_public_query(intro + "，请介绍转专业政策", {"name": "合成同学", "major": "计算机科学与技术"})
    assert "合成同学" not in sanitized.text and "转专业政策" in sanitized.text


def test_self_identified_name_repeated_elsewhere_cannot_escape_to_search():
    from xiaowo_web.evidence.privacy import QuerySafetyError
    try:
        result = sanitize_public_query("我是合成同学，请介绍合成同学所在专业的转专业政策", {"name": "合成同学"})
    except QuerySafetyError:
        return
    assert "合成同学" not in result.text


@pytest.mark.parametrize("public_context", ["物理学院", "2025级计算机科学与技术专业"])
def test_self_intro_with_department_prefix_redacts_name_and_keeps_public_context(public_context):
    result = sanitize_public_query(f"我是{public_context}的合成同学，请介绍转专业政策", {"name": "合成同学"})
    assert "合成同学" not in result.text
    assert public_context in result.text and "转专业政策" in result.text
