"""The answer must receive the same data presence as the already-rendered card."""
from agents.qa.nodes import _build_tool_summary


def summary(tool, result):
    return _build_tool_summary([{"tool": tool, "status": "done", "result": result}])


def test_cached_course_rows_are_not_hidden_by_upstream_failure_message():
    text = summary("search_courses", {
        "source": "fallback", "message": "教务接口暂时不可用，以下为本地课程数据，仅供参考",
        "courses": [{"course_name": "合成课程甲", "course_code": "SYN-A", "credits": 2},
                    {"course_name": "合成课程乙", "course_code": "SYN-B", "credits": 3}],
    })
    assert "共返回 2 门课程" in text
    assert "合成课程甲" in text and "SYN-B" in text
    assert "本地课程数据" in text and "仅供参考" in text


def test_empty_course_search_is_distinct_from_nonempty_cache():
    text = summary("search_courses", {"source": "fallback", "courses": [],
                                      "message": "教务接口暂时不可用，以下为本地课程数据，仅供参考"})
    assert "共返回 0 门课程" in text
    assert "没有匹配的课程条目" in text


def test_truncated_lesson_results_keep_pagination_evidence_in_summary():
    text = summary("search_all_lessons", {
        "source": "jw_lesson_search", "lessons": [{"course_name": "合成开课", "code": "SYN-1"}],
        "total": None, "matched_at_least": 57, "truncated": True,
        "message": "当前仅展示部分匹配结果，请缩小关键词。",
    })
    assert "合成开课" in text and "SYN-1" in text
    assert "至少 57" in text and "不能视作全量" in text
    assert "None" not in text


def test_week_summary_keeps_incomplete_course_warning_without_claiming_free_days():
    warning = "部分课程缺少可识别的排课时间，未完成课程时间核验。"
    text = summary("get_week_view", {"source": "real", "message": warning,
        "daily": {"周二": {"date": "2030-09-03", "events": []}}, "free_days": []})
    assert warning in text
    assert "暂无已知安排" in text and "尚未完整核验" in text
    assert "无安排" not in text


def test_complete_week_summary_keeps_confirmed_free_day():
    text = summary("get_week_view", {"source": "real", "message": "",
        "daily": {"周二": {"date": "2030-09-03", "events": []}}, "free_days": ["周二"]})
    assert "无安排 周二" in text
