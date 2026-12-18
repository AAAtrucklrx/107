"""Synthetic checks for the evidence and agenda text sent to the model."""
import pytest

from agents.qa.nodes import _build_tool_summary


def summary(tool, result, limit=64_000):
    return _build_tool_summary([{"tool": tool, "status": "done", "result": result}], char_limit=limit)


def test_evidence_uses_available_space_after_shorter_sources():
    body = "开头" + "甲" * 12_000 + "结尾"
    sources = [{"citation_marker": "【W1】", "excerpt": body},
               {"citation_marker": "【W2】", "excerpt": "较短的补充资料"}]
    text = summary("search_web", {"sources": sources}, 14_000)
    assert body in text and "【W2】" in text and "较短的补充资料" in text
    assert len(text) <= 14_000


def test_long_faq_keeps_separate_head_and_tail_excerpts():
    body = "快递站在东区。" + "甲" * 90_000 + "晚间改到南门。"
    row = {"citation_marker": "【K1】", "source_url": "https://example.org/station", "content": body}
    text = summary("search_faq", {"found": True, "results": [row]}, 18_000)
    assert len(text) <= 18_000
    assert "【K1】" in text and row["source_url"] in text
    assert "快递站在东区。" in text and "晚间改到南门。" in text
    assert "\n…（中段省略）…\n" in text


@pytest.mark.parametrize("tool", ["get_day_view", "get_week_view"])
def test_agenda_keeps_dates_and_events_alongside_missing_course_warning(tool):
    day = {"date": "2026-12-18", "day_of_week": "周五", "events": [
        {"title": f"预约{i}", "start_time": "08:00", "end_time": "09:00",
         "location": "一教", "description": "长说明" * 2_000} for i in range(21)]}
    data = day if tool == "get_day_view" else {"daily": {"周五": day}, "total_events": 21}
    text = summary(tool, {**data, "source": "calendar", "message": "缺少课表。"})
    for fact in ("2026-12-18", "周五", "08:00", "09:00", "预约0", "预约20", "一教", "缺少课表。"):
        assert fact in text
    assert "长说明" not in text and "无安排" not in text


def test_stale_schedule_and_exam_catalog_are_not_current_personal_results():
    schedule = summary("query_schedule", {"source": "real", "stale": True, "courses": []})
    assert "实时" not in schedule and "过期" in schedule
    exams = {"source": "real", "exams": [{"course": "图论"}]}
    catalog = summary("query_exam", exams)
    assert "全校" in catalog and "课表" in catalog and "核对" in catalog
    assert "个人考试" in summary("query_exam", {**exams, "source": "jw_personal"})


def test_followup_keeps_an_answer_in_the_middle_of_a_long_document():
    text = "校务公告" + "甲" * 50_000 + "快递站的主管科室是交通科。" + "乙" * 40_000 + "附件在此。"
    entry = {"tool": "search_faq", "status": "done", "args": {"query": "快递站 主管科室"},
             "result": {"found": True, "results": [{"content": text, "citation_marker": "【K1】"}]}}
    answer = _build_tool_summary([entry], char_limit=18_000)
    assert all(f in answer for f in ("【K1】", "校务公告", "交通科", "附件在此"))
    assert len(answer) <= 18_000 and entry["result"]["results"][0]["content"] == text
