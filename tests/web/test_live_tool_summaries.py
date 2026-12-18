"""The answer must receive the same data presence as the already-rendered card."""
import pytest

from agents.qa.nodes import _STRUCTURE_SPECS, _build_tool_summary, _emit_action, _tool_to_structured, act
from services.session_ctx import QaCancelled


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


def faculty_result():
    return {
        "match_mode": "org_fallback", "source": "campus_kb_official",
        "scholars": [{"name_zh": "李甲", "title": "副教授", "org_unit": "物理学院",
                      "research_areas": "量子测量", "faculty_url": "https://faculty.ustc.edu.cn/jia/",
                      "source_url": "https://physics.ustc.edu.cn/faculty/jia.htm"}],
        "org_units": [{"canonical_name": "物理学院", "unit_type": "school",
                       "parent": "中国科学技术大学", "source_url": "https://physics.ustc.edu.cn/"}],
        "labs": [{"name": "微纳测量实验室", "org_unit": "物理学院", "leader_name": "赵乙",
                  "research_areas": "光学检测", "lab_url": "https://lab.ustc.edu.cn/teams/optics/",
                  "source_url": "https://physics.ustc.edu.cn/labs/optics.htm"}],
    }


def test_oversized_faculty_summary_keeps_all_entity_types_and_links():
    result = faculty_result()
    result["scholars"][0]["research_areas"] += "、光学" * 6_000
    text = summary("query_faculty_and_org", result)
    assert len(text) <= 64_000
    assert "org_fallback" not in text
    for term in ("李甲", "副教授", "物理学院", "量子测量", "按院系", "方向", "核实", "光学检测", "赵乙",
                 "微纳测量实验室", "school", "中国科学技术大学"):
        assert term in text
    for group in ("scholars", "org_units", "labs"):
        for key, value in result[group][0].items():
            if key.endswith("_url"):
                assert value in text


def test_truncated_notice_summary_keeps_each_title_date_department_excerpt_and_url():
    notices = [{"title": f"答辩公示第{i}期", "published_at": "2026-11-27", "department": "计算机学院",
                "summary": f"会场{i}，" + "后续安排。" * 130, "source_url": f"https://cs.ustc.edu.cn/{i}/detail.htm"}
               for i in range(32)]
    text = summary("search_campus_notices", {"found": True, "results": notices})
    assert len(text) <= 64_000
    for i, row in enumerate(notices):
        assert all(row[key] in text for key in ("title", "published_at", "department", "source_url"))
        assert f"会场{i}，" in text


def test_web_summary_keeps_citation_links_excerpt_kind_and_limitations():
    sources = [
        {"citation_marker": "【W1】", "title": "通知", "display_url": "https://ustc.edu.cn/notice.htm",
         "excerpt_kind": "web_page", "level": "official_primary", "excerpt": "办理时间为周一。" + "细节" * 8_000},
        {"citation_marker": "【W2】", "title": "附件", "display_url": "https://ustc.edu.cn/attachment.pdf",
         "excerpt_kind": "link_only", "level": "official_primary"},
        {"citation_marker": "【W3】", "title": "攻略", "display_url": "https://example.org/guide",
         "excerpt_kind": "search_snippet", "level": "third_party", "excerpt": "可预约参观。"},
    ]
    text = summary("search_web", {"sources": sources, "limitations": ["部分结果仅标题和链接。"]})
    assert len(text) <= 64_000
    for row in sources:
        assert all(row[key] in text for key in ("citation_marker", "title", "display_url", "excerpt_kind", "level"))
    assert "办理时间为周一。" in text and "可预约参观。" in text and "部分结果仅标题和链接。" in text


def test_official_cards_use_returned_columns_and_align_follow_up_questions():
    faculty, notices = _tool_to_structured([
        {"tool": "query_faculty_and_org", "status": "done", "result": faculty_result()},
        {"tool": "search_campus_notices", "status": "done", "result": {"results": [
            {"title": "报名安排", "published_at": "2026-11-27", "department": "教务处", "summary": "请在周五前提交。"},
        ]}},
    ])
    rows = {row[0]: (row, q) for row, q in zip(faculty["rows"], faculty["row_questions"], strict=True)}
    teacher, question = rows["李甲"]
    assert {"副教授", "物理学院", "量子测量"} <= set(teacher)
    assert all(word in question for word in ("李甲", "研究方向", "评课"))
    lab, question = rows["微纳测量实验室"]
    assert {"物理学院", "光学检测"} <= set(lab) and "微纳测量实验室" in question
    assert notices["rows"] == [["报名安排", "教务处", "2026-11-27", "请在周五前提交。"]]
    assert notices["row_questions"] == ["请介绍《报名安排》的主要内容并提供官方通知链接。"]


def test_act_announces_faculty_in_chinese_with_its_preview():
    events = []
    result = act({"decision": "call_tool", "tool_calls": [{"tool": "query_faculty_and_org", "args": {}}],
                  "tool_registry": {"query_faculty_and_org": faculty_result},
                  "action_sink": lambda message, payload: events.append((message, payload))})
    assert result["tool_results"][0]["status"] == "done"
    [(message, card)] = events
    assert "官方师资与实验室" in message and "query_faculty_and_org" not in message
    assert card["source_tool"] == "query_faculty_and_org"


def test_action_sink_can_cancel_in_flight_answer():
    def cancel(message, payload):
        raise QaCancelled()

    with pytest.raises(QaCancelled):
        _emit_action({"action_sink": cancel}, "answer_delta", {"delta": "正文"})


def test_cancel_during_card_preparation_propagates(monkeypatch):
    def cancel(row):
        raise QaCancelled()

    monkeypatch.setitem(_STRUCTURE_SPECS["query_faculty_and_org"], "row", cancel)
    with pytest.raises(QaCancelled):
        _tool_to_structured([{"tool": "query_faculty_and_org", "status": "done", "result": faculty_result()}])


def test_web_summary_shares_long_excerpt_budget_across_all_ten_sources():
    sources = [{
        "citation_marker": f"【W{i}】", "title": f"独立站点{i}",
        "display_url": f"https://example.org/search/{i}", "excerpt_kind": "web_page",
        "excerpt": "甲" * 5_800 + f"第{i}个来源的后段" + "乙" * 4_000,
    } for i in range(1, 11)]
    text = summary("search_web", {"sources": sources})
    assert len(text) <= 64_000
    for i, row in enumerate(sources, start=1):
        assert all(row[key] in text for key in ("citation_marker", "title", "display_url"))
        assert f"第{i}个来源的后段" in text
