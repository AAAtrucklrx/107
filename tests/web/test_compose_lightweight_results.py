"""Answer failures retain readable data cards without dumping model-only summaries."""
from types import SimpleNamespace

import pytest
from langchain_core.runnables import Runnable

from agents.qa import nodes


class BoundaryModel(Runnable):
    """Only the external generation boundary is replaced; compose/cards stay real."""
    def __init__(self, mode):
        self.mode = mode

    def invoke(self, _input, config=None, **kwargs):
        if self.mode == "error":
            raise RuntimeError("synthetic generation failure")
        return SimpleNamespace(content="", response_metadata={})

    def stream(self, _input, config=None, **kwargs):
        if self.mode == "error":
            raise RuntimeError("synthetic generation failure")
        return iter(())


def selection():
    return {"tool": "query_course_selection", "status": "done", "result": {
        "source": "personal_cache", "stale": True, "semester": "2030春季",
        "fetched_at": "2030-02-25T08:00:00+08:00",
        "message": "上次成功读取的选课记录，当前刷新失败。",
        "selections": [
            {"course_name": f"合成课程{i}", "teacher": f"合成教师{i}", "credits": 2,
             "status": "已选", "time": "周一 第1-2节 1-8周", "location": "合成教室"}
            for i in range(1, 13)
        ],
    }}


def run_fallback(monkeypatch, results, mode="circuit", streaming=False):
    monkeypatch.setattr(nodes, "create_llm", lambda **kwargs: BoundaryModel(mode))
    state = {"query": "查看我的选课", "tool_results": results, "llm_down": mode == "circuit"}
    if streaming:
        state["action_sink"] = lambda *_args: None
    return nodes.compose(state)


@pytest.mark.parametrize("mode,streaming", [
    ("circuit", False), ("empty", False), ("error", False), ("empty", True), ("error", True),
])
def test_all_generation_failure_paths_keep_full_card_without_repeating_rows(monkeypatch, mode, streaming):
    out = run_fallback(monkeypatch, [selection()], mode, streaming)
    assert len(out.get("structured", [])) == 1
    card = out["structured"][0]
    assert len(card["rows"]) == 12
    assert card["rows"][0][0] == "合成课程1"
    assert card["rows"][-1][0] == "合成课程12"
    assert "合成课程1" not in out["answer"]
    assert "合成教师" not in out["answer"]
    assert "[query_course_selection]" not in out["answer"]
    assert "12" in out["answer"]
    assert "当前刷新失败" in out["answer"]
    assert card["stale"] is True
    assert "缓存" in card["source_label"]
    assert "2030春季" in card["range_label"]
    assert "无冲突" not in out["answer"]


def test_selection_card_retains_arrangements_when_summary_stops_listing_every_course():
    card = nodes._tool_to_structured([selection()])[0]
    cells = dict(zip(card["columns"], card["rows"][0]))
    assert cells["时间"] == "周一 第1-2节 1-8周"
    assert cells["地点"] == "合成教室"


def test_mixed_fallback_preserves_unrepresented_conflict_and_missing_data(monkeypatch):
    conflict = {"tool": "check_course_conflict", "status": "done", "result": {
        "source": "real", "total": 2, "conflict_count": 1,
        "courses": [{"name": "其他课程甲"}, {"name": "其他课程乙"}],
        "conflicts": [{"course_a": "其他课程甲", "course_b": "其他课程乙", "day": "周一",
                       "reason": "第1-2节重叠", "weeks_unknown": True}],
        "time_incomplete": ["其他课程丙"], "missing": [],
    }}
    out = run_fallback(monkeypatch, [selection(), conflict])
    assert len(out.get("structured", [])) == 1
    assert "其他课程甲" in out["answer"] and "其他课程乙" in out["answer"]
    assert "第1-2节重叠" in out["answer"]
    assert "周次未知" in out["answer"] and "时间不全" in out["answer"]
    assert "合成课程12" not in out["answer"]


def test_mixed_same_tool_failure_is_not_hidden_by_another_successful_card(monkeypatch):
    failed = {"tool": "query_course_selection", "status": "error", "result": {"error": "合成目标学期未读取成功"}}
    out = run_fallback(monkeypatch, [selection(), failed])
    assert "未读取成功" in out["answer"]
    assert len(out.get("structured", [])) == 1


def test_no_card_fallback_keeps_lesson_data_and_truncation_scope(monkeypatch):
    out = run_fallback(monkeypatch, [{"tool": "search_all_lessons", "status": "done", "result": {
        "source": "jw_lesson_search", "lessons": [
            {"course_name": "唯一开课结果", "code": "SYN-001", "teachers": "合成教师", "schedule": "周三上午"}],
        "total": None, "matched_at_least": 57, "truncated": True,
    }}])
    assert "唯一开课结果" in out["answer"] and "SYN-001" in out["answer"]
    assert "至少 57" in out["answer"] and "不能视作全量" in out["answer"]


def test_official_grade_aggregate_survives_compact_fallback_without_recalculation(monkeypatch):
    out = run_fallback(monkeypatch, [{"tool": "query_grade", "status": "done", "result": {
        "grade_contract_version": 2, "source": "personal_cache", "stale": True,
        "semester": "2030春季", "detail_filter": {"course_name": "合成成绩课程"},
        "statistics": {"gpa": 3.42, "completed_credits": 18, "failed_credits": 2,
                       "total_credits": 20, "weighted_score": 84.5, "arithmetic_score": 85},
        "grades": [{"course_name": "合成成绩课程", "score": "优秀", "credits": 2, "gpa": 4.3}],
    }}])
    assert len(out.get("structured", [])) == 1
    assert "3.42" in out["answer"] and "18" in out["answer"]
    assert "整个所选学期" in out["answer"]
    assert "GPA：4.3" not in out["answer"]


def test_unknown_completed_program_data_is_not_reported_as_zero_progress(monkeypatch):
    out = run_fallback(monkeypatch, [{"tool": "get_program_progress", "status": "done", "result": {
        "source": "generic", "name": "合成专业通用方案", "taken_courses_known": False,
        "required_taken": 0, "required_total": 2, "credits_taken": 0, "credits_required": 4, "percent": 0,
        "required_remaining": [{"name": "合成必修甲", "credit": 2}, {"name": "合成必修乙", "credit": 2}],
    }}])
    assert len(out.get("structured", [])) == 1
    assert "已修记录" in out["answer"]
    assert "完成度为 0" not in out["answer"] and "0%" not in out["answer"]
    assert "非个人方案" in out["structured"][0]["source_label"]

@pytest.mark.parametrize("mode,streaming", [("circuit", False), ("empty", False), ("error", False), ("empty", True), ("error", True)])
def test_failed_compose_never_dumps_unmatched_candidates(monkeypatch, mode, streaming):
    monkeypatch.setattr(nodes, "create_llm", lambda **kwargs: BoundaryModel(mode))
    state = {"query": "查看我的选课", "tool_results": [selection()], "llm_down": mode == "circuit",
             "candidates_found": False, "candidates": [{"title": "无关打印指南", "content": "打印价格不得混入选课回答", "score": 0.12, "is_official": False}]}
    if streaming:
        state["action_sink"] = lambda *_args: None
    out = nodes.compose(state)
    assert "打印" not in out["answer"]
    assert "score=" not in out["answer"]
    assert "is_official" not in out["answer"]
    assert len(out["structured"][0]["rows"]) == 12


def test_failed_compose_formats_matched_knowledge_without_debug_fields():
    out = nodes.compose({"query": "补办学生证", "llm_down": True, "candidates_found": True,
                         "candidates": [{"title": "补办指南", "source": "教务处", "content": "学生证补办需提交申请。", "score": .85, "is_official": True}]})
    assert "学生证补办需提交申请" in out["answer"]
    assert "教务处" in out["answer"]
    assert "score=" not in out["answer"]
    assert "is_official" not in out["answer"]


def test_failed_compose_without_tools_or_matches_has_no_raw_candidate():
    out = nodes.compose({"query": "合成未知问题", "llm_down": True, "candidates_found": False,
                         "candidates": [{"content": "无关打印信息", "score": .1}]})
    assert "打印" not in out["answer"]
    assert "score=" not in out["answer"]
